using Microsoft.EntityFrameworkCore;
using MusicRecognition.Application;
using MusicRecognition.Infrastructure.Persistence.Configurations;

namespace MusicRecognition.Infrastructure;

// 数据库上下文：整个基础设施层访问 PostgreSQL 的唯一入口。
// 映射识谱任务、修订，以及本地 Agent 的设备与租约；表名和列名由 Migrations 决定。
// 表名和列名由 Migrations 目录里的迁移文件决定，这里只暴露集合入口。
public sealed class ScoreDb(DbContextOptions<ScoreDb> options) : DbContext(options)
{
    // 两张表的查询入口：Jobs 存任务进度，Revisions 存每次识别的结果快照。
    public DbSet<ScoreJob> Jobs => Set<ScoreJob>();
    public DbSet<ScoreRevision> Revisions => Set<ScoreRevision>();
    public DbSet<AgentDevice> AgentDevices => Set<AgentDevice>();
    public DbSet<AgentLease> AgentLeases => Set<AgentLease>();

    // 建表规则拆到 Configurations 目录的配置类里，这里只负责挂上。
    protected override void OnModelCreating(ModelBuilder model)
    {
        model.ApplyConfiguration(new ScoreJobConfiguration());
        model.ApplyConfiguration(new ScoreRevisionConfiguration());
        model.ApplyConfiguration(new AgentDeviceConfiguration());
        model.ApplyConfiguration(new AgentLeaseConfiguration());
    }
}
