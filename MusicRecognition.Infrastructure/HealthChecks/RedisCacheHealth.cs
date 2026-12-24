using Microsoft.Extensions.Caching.Distributed;
using Microsoft.Extensions.Diagnostics.HealthChecks;

namespace MusicRecognition.Infrastructure.HealthChecks;

// Redis 是可选缓存：不可达时报告 Degraded（HTTP 200），让服务继续用数据库工作，同时暴露缓存降级。
public sealed class RedisCacheHealth(IDistributedCache cache) : IHealthCheck
{
    private const string ProbeKey = "musicrecognition:health:probe";

    public async Task<HealthCheckResult> CheckHealthAsync(HealthCheckContext context, CancellationToken cancellationToken = default)
    {
        try
        {
            await cache.GetAsync(ProbeKey, cancellationToken);
            return HealthCheckResult.Healthy("Redis revision cache is reachable.");
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { throw; }
        catch (Exception error)
        {
            return HealthCheckResult.Degraded("Redis revision cache is unavailable; reads fall back to PostgreSQL.", error);
        }
    }
}
