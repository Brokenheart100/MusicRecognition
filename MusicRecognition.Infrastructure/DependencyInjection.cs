using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Caching.Distributed;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Infrastructure.Agents;
using MusicRecognition.Infrastructure.BackgroundJobs;
using MusicRecognition.Infrastructure.Caching;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.HealthChecks;
using MusicRecognition.Infrastructure.Local;
using MusicRecognition.Infrastructure.Persistence.Repositories;
using MusicRecognition.Infrastructure.Recognition;
using MusicRecognition.Infrastructure.Storage;
using TickerQ.DependencyInjection;
using TickerQ.EntityFrameworkCore.Customizer;
using TickerQ.EntityFrameworkCore.DependencyInjection;
using TickerQ.Utilities;

namespace MusicRecognition.Infrastructure;

// 基础设施层的“装配说明书”：把配置、数据库、文件存储、识谱引擎和后台任务注册进依赖注入容器。
// 可以理解为开店前的准备工作——先把人、货、设备登记进花名册，后面谁要用直接按名字取。
// API 和服务 Worker 共用这里；worker=true 时额外加上后台任务相关的组件。
public static class DependencyInjection
{
    // 注册识谱相关的全部服务；worker 参数区分“只提供接口的 API”和“真正干活的 Worker”。
    // 接收 IHostApplicationBuilder 是为了复用 Aspire 的 Redis 客户端注册（连接、日志与遥测）。
    public static IHostApplicationBuilder AddRecognition(this IHostApplicationBuilder builder, bool worker)
    {
        var services = builder.Services;
        var config = builder.Configuration;
        // 从配置的 Recognition 节读出参数；没有配置节时用空对象，靠下面校验兜底。
        var options = config.GetSection("Recognition").Get<RecognitionOptions>() ?? new();
        // 启动时就把明显写错的配置挡下：路径必填，超时 10~1800 秒，并发 1~4，空间上限 1 TiB。
        if (string.IsNullOrWhiteSpace(options.DataRoot) || string.IsNullOrWhiteSpace(options.RepositoryRoot) || options.TimeoutSeconds is < 10 or > 1800 || options.WorkerCount is < 1 or > 4 || options.MinimumFreeSpaceMiB is < 0 or > 1048576)
            throw new InvalidOperationException("Configure Recognition RepositoryRoot, DataRoot and TimeoutSeconds (10..1800).");
        // 配置和文件存储整个进程只放一份；其余按请求或任务创建，避免共享数据库上下文。
        services.AddSingleton(options); services.AddSingleton<IScoreStorage, FileStorage>(); services.AddSingleton<IRecognitionSettingsStore, FileRecognitionSettingsStore>();
        // 本地 Agent 协调层默认关闭；打开时校验注册令牌、租约和配额配置。
        var agent = config.GetSection("Agent").Get<AgentOptions>() ?? new();
        agent.Validate();
        services.AddSingleton(agent);
        services.AddScoped<AgentCoordinationService>();
        // 本机引擎管理默认关闭；只有本机运行器会打开，服务器部署不暴露安装接口。
        var local = config.GetSection("LocalHost").Get<LocalHostOptions>() ?? new();
        services.AddSingleton(local);
        services.AddSingleton<LocalEngineService>();
        services.AddSingleton<LocalEngineProvisioner>();
        // Redis 只缓存已就绪的不可变修订；没有连接串时退回空缓存，独立运行不强制依赖 Redis。
        var cacheOptions = config.GetSection("RevisionCache").Get<RevisionCacheOptions>() ?? new();
        cacheOptions.Validate();
        services.AddSingleton(cacheOptions);
        if (!string.IsNullOrWhiteSpace(config.GetConnectionString("redis")))
        {
            // 关闭组件自带的健康检查，改用 Degraded 探针：Redis 故障时 API/Worker 仍可用数据库工作。
            builder.AddRedisDistributedCache("redis", settings =>
            {
                settings.DisableHealthChecks = true;
                settings.DisableAutoActivation = true;
            }, options =>
            {
                options.AbortOnConnectFail = false;
                options.ConnectTimeout = 1000;
                options.SyncTimeout = 1000;
                options.AsyncTimeout = 1000;
            });
            services.AddSingleton<IRevisionCache>(sp => new RedisRevisionCache(
                sp.GetRequiredService<IDistributedCache>(), cacheOptions, sp.GetRequiredService<ILogger<RedisRevisionCache>>()));
            services.AddHealthChecks().AddCheck<RedisCacheHealth>("redis-cache");
        }
        else
        {
            services.AddSingleton<IRevisionCache>(NullRevisionCache.Instance);
        }
        // 连接串缺失就直接启动失败，不要等第一次请求才发现连不上数据库。
        var connection = config.GetConnectionString("recognitiondb") ?? throw new InvalidOperationException("Missing recognitiondb connection string.");
        services.AddDbContext<ScoreDb>(o => o.UseNpgsql(connection));
        // 注册基础健康检查：数据库能否连上、谱面存储目录能否写入；配置 Redis 时另有缓存探针。
        services.AddHealthChecks().AddCheck<DatabaseHealth>("recognitiondb").AddCheck<DataStorageHealth>("score-storage");
        // 仓储、用例服务和识别引擎都按作用域注册；ToolEngine 同时以具体类型注册，供内部直接取用。
        services.AddScoped<IScoreRepository, ScoreRepository>(); services.AddScoped<IScoreService, ScoreService>(); services.AddScoped<IRecognitionEngine, ToolEngine>(); services.AddScoped<ScoreProcessor>();
        services.AddScoped<ToolEngine>();
        // 只有 Worker 进程才需要后台任务：API 只写领域表，由 Worker 的 outbox 调度器投递给 TickerQ。
        if (worker)
        {
            // 启动时检查 Python、PDF 工具等依赖，并把检查结果暴露成健康检查。
            services.AddSingleton<RecognitionRuntime>();
            services.AddHealthChecks().AddCheck<RecognitionRuntime>("recognition-runtime");
            // 识谱默认由源码生成器声明为单并发；这里按 Recognition:WorkerCount 覆盖，支持有足够内存时调高识谱并发。
            // 排版函数始终另占 1 个槽位，TickerQ 全局并发 = 识谱并发 + 1，因此识谱进行中排版也能立即开始。
            TickerFunctionProvider.Configure(ScoreTickerJobs.RecognizeFunction, maxConcurrency: options.WorkerCount);
            services.AddTickerQ(ticker =>
            {
                ticker.ConfigureScheduler(scheduler => ConfigureTickerQScheduler(scheduler, options));
                // TickerQ 与业务共用一个 PostgreSQL 库和 ScoreDb 迁移历史；映射在 ScoreDb.OnModelCreating 中完成。
                ticker.AddOperationalStore(ef => ef
                    .SetSchema(ScoreDb.TickerSchema)
                    .UseApplicationDbContext<ScoreDb>(ConfigurationType.IgnoreModelCustomizer));
            });
            // 调度服务负责把数据库里“排队中”的任务真正投递给 TickerQ。
            services.AddHostedService<DispatchService>();
        }
        // 租约回收只由 API 进程运行，避免 API 和 Worker 同时回收同一批租约。
        if (!worker && agent.Enabled) services.AddHostedService<AgentLeaseReaper>();
        return builder;
    }
    // TickerQ 的并发池只设一个总上限；真正隔离识谱与排版的是 ScoreTickerJobs 上各自的 maxConcurrency 闸门。
    // 识谱占 WorkerCount 个槽，排版固定占 1 个专用槽，所以总并发为 WorkerCount + 1（默认 2）。
    internal static void ConfigureTickerQScheduler(SchedulerOptionsBuilder scheduler, RecognitionOptions options)
    {
        scheduler.MaxConcurrency = options.WorkerCount + 1;
        scheduler.MinPollingInterval = TimeSpan.FromSeconds(1);
    }
    // 启动时执行数据库迁移，把表结构升到最新版本（没有变化时什么也不做）。
    public static async Task MigrateRecognitionAsync(this IServiceProvider provider, CancellationToken ct = default)
    { await using var scope = provider.CreateAsyncScope(); await scope.ServiceProvider.GetRequiredService<ScoreDb>().Database.MigrateAsync(ct); }
}
