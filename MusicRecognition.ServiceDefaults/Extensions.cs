using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.ServiceDiscovery;
using OpenTelemetry.Metrics;
using OpenTelemetry.Trace;
using Wolverine;

namespace MusicRecognition.ServiceDefaults;

// 本项目各 .NET 服务的公共默认配置：Critter Stack 的 OpenTelemetry / 健康检查、
// 项目自己的工具调用遥测，以及 Aspire 服务发现和默认 HTTP 韧性。
// API 与 Worker 在启动时调用 AddServiceDefaults，在构建应用后调用 MapDefaultEndpoints。
public static class Extensions
{
    // 与 Infrastructure 的 ProcessingTelemetry.Name 保持一致；ServiceDefaults 不反向引用 Infrastructure。
    private const string ProjectTelemetryName = "MusicRecognition.Processing";

    public static TBuilder AddServiceDefaults<TBuilder>(this TBuilder builder) where TBuilder : IHostApplicationBuilder
    {
        // WolverineFx.ServiceDefaults：Critter Stack 的 OTel 日志 / 指标 / 追踪，以及 /health、/alive 所需的健康检查。
        // 当前 API / Worker 尚未启动 Wolverine 运行时；包里的 wolverine* 就绪检查在未配置 Wolverine 时仍会返回 Healthy。
        builder.AddCritterStackServiceDefaults();

        // 只补项目自己的工具调用遥测与进程运行时指标；ASP.NET Core、HttpClient、Critter Stack 的 instrumentation 由上面的包统一注册。
        builder.AddProjectTelemetry();

        builder.Services.AddServiceDiscovery();

        builder.Services.ConfigureHttpClientDefaults(http =>
        {
            // Turn on resilience by default
            http.AddStandardResilienceHandler();

            // Turn on service discovery by default
            http.AddServiceDiscovery();
        });

        // Uncomment the following to restrict the allowed schemes for service discovery.
        builder.Services.Configure<ServiceDiscoveryOptions>(options =>
        {
            options.AllowedSchemes = ["https"];
        });

        return builder;
    }

    // 只需要 OTel 时单独调用：Critter Stack 日志 / 指标 / 追踪 + 项目自定义遥测（已含 OTLP 导出器开关）。
    public static TBuilder ConfigureOpenTelemetry<TBuilder>(this TBuilder builder) where TBuilder : IHostApplicationBuilder
    {
        builder.ConfigureCritterStackOpenTelemetry();
        builder.AddProjectTelemetry();
        return builder;
    }

    // 只需要健康检查时单独调用：self（live）+ wolverine / wolverine-listeners / wolverine-transports（ready）。
    public static TBuilder AddDefaultHealthChecks<TBuilder>(this TBuilder builder) where TBuilder : IHostApplicationBuilder
    {
        builder.AddCritterStackHealthChecks();
        return builder;
    }

    // 映射 /health（全部检查）和 /alive（只跑 live 标签）；与 Aspire AppHost 的 WithHttpHealthCheck("/health") 对齐。
    public static WebApplication MapDefaultEndpoints(this WebApplication app)
    {
        app.MapCritterStackDefaultEndpoints();
        return app;
    }

    private static TBuilder AddProjectTelemetry<TBuilder>(this TBuilder builder) where TBuilder : IHostApplicationBuilder
    {
        // ConfigureCritterStackOpenTelemetry 已建立 OTel 管线；这里向同一个 MeterProvider / TracerProvider 追加项目自己的 Meter 与 ActivitySource。
        builder.Services.ConfigureOpenTelemetryMeterProvider(metrics => metrics
            .AddRuntimeInstrumentation()
            .AddMeter(ProjectTelemetryName));
        builder.Services.ConfigureOpenTelemetryTracerProvider(tracing => tracing.AddSource(ProjectTelemetryName));

        return builder;
    }
}
