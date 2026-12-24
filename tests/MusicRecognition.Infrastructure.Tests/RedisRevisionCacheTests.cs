using Microsoft.Extensions.Caching.Distributed;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Microsoft.Extensions.Logging.Abstractions;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Caching;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.HealthChecks;
using Xunit;

public sealed class RedisRevisionCacheTests
{
    [Fact]
    public async Task Round_trips_revision_and_sets_absolute_ttl()
    {
        var backend = new FakeDistributedCache();
        var cache = new RedisRevisionCache(backend, new RevisionCacheOptions { TtlMinutes = 15 }, NullLogger<RedisRevisionCache>.Instance);
        var jobId = Guid.NewGuid();
        var view = new RevisionView(2, "Ready", Snapshot(), null);

        await cache.SetAsync(jobId, 2, view, CancellationToken.None);
        var loaded = await cache.GetAsync(jobId, 2, CancellationToken.None);

        Assert.NotNull(loaded);
        Assert.Equal(ScoreJson.Write(view), ScoreJson.Write(loaded!));
        Assert.Equal(TimeSpan.FromMinutes(15), backend.LastOptions!.AbsoluteExpirationRelativeToNow);
        Assert.Equal(RedisRevisionCache.Key(jobId, 2), Assert.Single(backend.Items).Key);
    }

    [Fact]
    public async Task Keys_isolate_jobs_and_versions()
    {
        var backend = new FakeDistributedCache();
        var cache = new RedisRevisionCache(backend, new RevisionCacheOptions(), NullLogger<RedisRevisionCache>.Instance);
        var firstJob = Guid.NewGuid();
        var secondJob = Guid.NewGuid();
        await cache.SetAsync(firstJob, 1, new RevisionView(1, "Ready", Snapshot(), null), CancellationToken.None);
        await cache.SetAsync(firstJob, 2, new RevisionView(2, "Ready", Snapshot(), "old-error"), CancellationToken.None);
        await cache.SetAsync(secondJob, 1, new RevisionView(1, "Ready", Snapshot(), "other-job"), CancellationToken.None);

        Assert.Null((await cache.GetAsync(firstJob, 1, CancellationToken.None))!.ErrorCode);
        Assert.Equal("old-error", (await cache.GetAsync(firstJob, 2, CancellationToken.None))!.ErrorCode);
        Assert.Equal("other-job", (await cache.GetAsync(secondJob, 1, CancellationToken.None))!.ErrorCode);
        Assert.Null(await cache.GetAsync(secondJob, 2, CancellationToken.None));
    }

    [Fact]
    public async Task Corrupt_payload_is_treated_as_cache_miss()
    {
        var backend = new FakeDistributedCache();
        var cache = new RedisRevisionCache(backend, new RevisionCacheOptions(), NullLogger<RedisRevisionCache>.Instance);
        var jobId = Guid.NewGuid();
        backend.Items[RedisRevisionCache.Key(jobId, 1)] = "not-json"u8.ToArray();

        Assert.Null(await cache.GetAsync(jobId, 1, CancellationToken.None));
    }

    [Fact]
    public async Task Redis_failure_falls_back_without_throwing()
    {
        var backend = new FakeDistributedCache { ThrowOnAccess = true };
        var cache = new RedisRevisionCache(backend, new RevisionCacheOptions(), NullLogger<RedisRevisionCache>.Instance);
        var jobId = Guid.NewGuid();

        Assert.Null(await cache.GetAsync(jobId, 1, CancellationToken.None));
        await cache.SetAsync(jobId, 1, new RevisionView(1, "Ready", Snapshot(), null), CancellationToken.None);
        Assert.Empty(backend.Items);
    }

    [Fact]
    public async Task Failure_opens_brief_circuit_and_recovers_after_backoff()
    {
        var backend = new FakeDistributedCache { ThrowOnAccess = true };
        var clock = new FakeTimeProvider(new DateTimeOffset(2026, 12, 24, 8, 0, 0, TimeSpan.Zero));
        var cache = new RedisRevisionCache(backend, new RevisionCacheOptions { FailureBackoffSeconds = 15 },
            NullLogger<RedisRevisionCache>.Instance, clock);
        var jobId = Guid.NewGuid();

        Assert.Null(await cache.GetAsync(jobId, 1, CancellationToken.None));
        Assert.Equal(1, backend.AccessCount);
        Assert.Null(await cache.GetAsync(jobId, 1, CancellationToken.None));
        Assert.Equal(1, backend.AccessCount);
        await cache.SetAsync(jobId, 1, new RevisionView(1, "Ready", Snapshot(), null), CancellationToken.None);
        Assert.Equal(1, backend.AccessCount);

        backend.ThrowOnAccess = false;
        clock.Now = clock.Now.AddSeconds(15);
        await cache.SetAsync(jobId, 1, new RevisionView(1, "Ready", Snapshot(), null), CancellationToken.None);
        Assert.Equal(2, backend.AccessCount);
        Assert.NotNull(await cache.GetAsync(jobId, 1, CancellationToken.None));
        Assert.Equal(3, backend.AccessCount);
    }

    [Theory]
    [InlineData(0, 15)]
    [InlineData(1441, 15)]
    [InlineData(30, -1)]
    [InlineData(30, 301)]
    public void Options_reject_out_of_range_values(int ttlMinutes, int failureBackoffSeconds)
    {
        var error = Assert.Throws<InvalidOperationException>(() => new RevisionCacheOptions
        {
            TtlMinutes = ttlMinutes, FailureBackoffSeconds = failureBackoffSeconds
        }.Validate());
        Assert.StartsWith("RevisionCache:", error.Message);
    }

    [Fact]
    public async Task Health_check_is_healthy_when_cache_responds_and_degraded_when_unavailable()
    {
        var backend = new FakeDistributedCache();
        var health = new RedisCacheHealth(backend);
        Assert.Equal(HealthStatus.Healthy, (await health.CheckHealthAsync(null!, CancellationToken.None)).Status);

        backend.ThrowOnAccess = true;
        Assert.Equal(HealthStatus.Degraded, (await health.CheckHealthAsync(null!, CancellationToken.None)).Status);
    }

    private static ScoreSnapshot Snapshot() => new(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC, [], [], AnnotationStyle.Default);

    private sealed class FakeDistributedCache : IDistributedCache
    {
        public Dictionary<string, byte[]> Items { get; } = [];
        public DistributedCacheEntryOptions? LastOptions { get; private set; }
        public bool ThrowOnAccess { get; set; }
        public int AccessCount { get; private set; }

        public byte[]? Get(string key) => throw new NotSupportedException();
        public Task<byte[]?> GetAsync(string key, CancellationToken token = default)
        {
            AccessCount++;
            if (ThrowOnAccess) throw new InvalidOperationException("redis unavailable");
            return Task.FromResult(Items.TryGetValue(key, out var value) ? value : null);
        }
        public void Set(string key, byte[] value, DistributedCacheEntryOptions options) => throw new NotSupportedException();
        public Task SetAsync(string key, byte[] value, DistributedCacheEntryOptions options, CancellationToken token = default)
        {
            AccessCount++;
            if (ThrowOnAccess) throw new InvalidOperationException("redis unavailable");
            Items[key] = value;
            LastOptions = options;
            return Task.CompletedTask;
        }
        public void Refresh(string key) => throw new NotSupportedException();
        public Task RefreshAsync(string key, CancellationToken token = default) => Task.CompletedTask;
        public void Remove(string key) => throw new NotSupportedException();
        public Task RemoveAsync(string key, CancellationToken token = default) => Task.CompletedTask;
    }

    private sealed class FakeTimeProvider(DateTimeOffset now) : TimeProvider
    {
        public DateTimeOffset Now { get; set; } = now;
        public override DateTimeOffset GetUtcNow() => Now;
    }
}
