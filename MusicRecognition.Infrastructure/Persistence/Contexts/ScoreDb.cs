using Microsoft.EntityFrameworkCore;
using MusicRecognition.Application;
using MusicRecognition.Infrastructure.Persistence.Configurations;
using TickerQ.EntityFrameworkCore.Configurations;
using TickerQ.Utilities.Entities;

namespace MusicRecognition.Infrastructure;

// 数据库上下文：整个基础设施层访问 PostgreSQL 的唯一入口。
// 映射识谱任务、修订、本地 Agent 的设备与租约，以及 TickerQ 的持久任务表；表名和列名由 Migrations 决定。
public sealed class ScoreDb(DbContextOptions<ScoreDb> options) : DbContext(options)
{
    // TickerQ 运行库与业务表共用一个 PostgreSQL 库和迁移历史，单独放在 ticker schema。
    public const string TickerSchema = "ticker";
    // 两张业务表的查询入口：Jobs 存任务进度，Revisions 存每次识别的结果快照。
    public DbSet<ScoreJob> Jobs => Set<ScoreJob>();
    public DbSet<ScoreRevision> Revisions => Set<ScoreRevision>();
    public DbSet<AgentDevice> AgentDevices => Set<AgentDevice>();
    public DbSet<AgentLease> AgentLeases => Set<AgentLease>();

    // 建表规则拆到 Configurations 目录的配置类里；TickerQ 的表映射由它提供的配置类挂上。
    protected override void OnModelCreating(ModelBuilder model)
    {
        model.ApplyConfiguration(new ScoreJobConfiguration());
        model.ApplyConfiguration(new ScoreRevisionConfiguration());
        model.ApplyConfiguration(new AgentDeviceConfiguration());
        model.ApplyConfiguration(new AgentLeaseConfiguration());
        model.ApplyConfiguration(new TimeTickerConfigurations<TimeTickerEntity>(TickerSchema));
        model.ApplyConfiguration(new CronTickerConfigurations<CronTickerEntity>(TickerSchema));
        model.ApplyConfiguration(new CronTickerOccurrenceConfigurations<CronTickerEntity>(TickerSchema));
    }
}
