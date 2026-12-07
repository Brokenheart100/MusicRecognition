using System.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Diagnostics;

namespace MusicRecognition.Infrastructure.Agents;

// 租约回收器：只由 API 进程运行。设备离线或崩溃后，过期租约会被释放，任务重新回到 Queued。
// 使用 PostgreSQL 的行锁，避免和刚到达的心跳互相覆盖。
public sealed class AgentLeaseReaper(IServiceScopeFactory scopes, ILogger<AgentLeaseReaper> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromSeconds(15));
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                if (!await timer.WaitForNextTickAsync(stoppingToken)) break;
                await using var scope = scopes.CreateAsyncScope();
                var db = scope.ServiceProvider.GetRequiredService<ScoreDb>();
                var options = scope.ServiceProvider.GetRequiredService<AgentOptions>();
                if (options.Enabled) await ReapAsync(db, options, stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested) { break; }
            catch (Exception e) { logger.LogWarning("Agent 租约回收失败，下一轮重试：{ExceptionDetail}", LogRedaction.Exception(e)); }
        }
    }

    private static async Task ReapAsync(ScoreDb db, AgentOptions options, CancellationToken ct)
    {
        var now = DateTimeOffset.UtcNow;
        await using var tx = await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct);
        var expired = await db.AgentLeases
            .FromSqlInterpolated($"SELECT * FROM \"AgentLeases\" WHERE \"State\" = 'Leased' AND \"ExpiresAt\" < {now} FOR UPDATE")
            .ToListAsync(ct);
        if (expired.Count == 0)
        {
            await tx.CommitAsync(ct);
            return;
        }
        foreach (var lease in expired)
        {
            var job = await db.Jobs.SingleOrDefaultAsync(j => j.Id == lease.TaskId, ct);
            if (job is not null && job.State == "Queued" && job.CurrentRevision == 0)
            {
                job.BackgroundId = null;
                job.UpdatedAt = now;
                if (job.CancelRequested) { job.State = "Cancelled"; job.ErrorCode = null; job.ErrorMessage = null; }
                else { job.ErrorCode = "lease-expired"; job.ErrorMessage = "The agent lease expired before the task completed."; }
            }
            lease.State = "Released";
            lease.CompletedAt = now;
            lease.ErrorCode = "lease-expired";
        }
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
    }
}