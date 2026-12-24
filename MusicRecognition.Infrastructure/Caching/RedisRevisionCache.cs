using System.Globalization;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Caching.Distributed;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Diagnostics;

namespace MusicRecognition.Infrastructure.Caching;

// Redis 修订缓存：只保存已就绪的不可变修订，键里只有任务 ID 和版本号，不含访问令牌。
// Redis 故障时记录告警并回退到数据库；一次失败后短暂熔断，避免每个请求都等待连接超时和刷告警。
public sealed class RedisRevisionCache(IDistributedCache cache, RevisionCacheOptions options, ILogger<RedisRevisionCache> logger, TimeProvider? timeProvider = null) : IRevisionCache
{
    private const string KeyPrefix = "musicrecognition:revision:v1:";
    private readonly TimeSpan ttl = TimeSpan.FromMinutes(options.TtlMinutes);
    private readonly TimeProvider time = timeProvider ?? TimeProvider.System;
    private long blockedUntilUtcTicks;

    public async Task<RevisionView?> GetAsync(Guid jobId, int version, CancellationToken ct)
    {
        if (IsCircuitOpen()) return null;
        byte[]? payload;
        try
        {
            payload = await cache.GetAsync(Key(jobId, version), ct);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
        catch (Exception error)
        {
            OpenCircuit();
            logger.LogWarning("Redis revision cache read failed; falling back to PostgreSQL: {ExceptionType}: {ExceptionDetail}",
                error.GetType().Name, Detail(error));
            return null;
        }
        CloseCircuit();
        if (payload is null) return null;
        try
        {
            return ScoreJson.Read<RevisionView>(Encoding.UTF8.GetString(payload));
        }
        catch (JsonException error)
        {
            // 损坏的缓存项不等于 Redis 不可用：按未命中回源，由随后的写入覆盖。
            logger.LogWarning("Redis revision cache payload is invalid; ignoring it: {ExceptionDetail}", Detail(error));
            return null;
        }
    }

    public async Task SetAsync(Guid jobId, int version, RevisionView revision, CancellationToken ct)
    {
        if (IsCircuitOpen()) return;
        try
        {
            var payload = Encoding.UTF8.GetBytes(ScoreJson.Write(revision));
            await cache.SetAsync(Key(jobId, version), payload,
                new DistributedCacheEntryOptions { AbsoluteExpirationRelativeToNow = ttl }, ct);
            CloseCircuit();
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
        catch (Exception error)
        {
            OpenCircuit();
            logger.LogWarning("Redis revision cache write failed; continuing without caching: {ExceptionType}: {ExceptionDetail}",
                error.GetType().Name, Detail(error));
        }
    }

    internal static string Key(Guid jobId, int version) => KeyPrefix + jobId.ToString("N") + ":" + version.ToString(CultureInfo.InvariantCulture);

    // 熔断只记录“下一次允许尝试”的 UTC ticks；并发请求读到未来时间就直接回源数据库，不阻塞等待。
    private bool IsCircuitOpen() => time.GetUtcNow().UtcTicks < Interlocked.Read(ref blockedUntilUtcTicks);

    private void OpenCircuit() => Interlocked.Exchange(ref blockedUntilUtcTicks,
        time.GetUtcNow().AddSeconds(options.FailureBackoffSeconds).UtcTicks);

    private void CloseCircuit() => Interlocked.Exchange(ref blockedUntilUtcTicks, 0);

    // 连接异常消息可能带上客户端、线程池等长诊断信息；只保留脱敏后的短摘要，避免每次请求刷屏。
    private static string Detail(Exception error)
    {
        var text = LogRedaction.Text(error.Message);
        return text.Length <= 300 ? text : text[..300] + "...";
    }
}
