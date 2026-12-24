using System.Security.Cryptography;
using System.Text;
using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.ValueObjects;
using Xunit;

public sealed class RevisionCacheTests
{
    private const string Token = "0123456789abcdef0123456789abcdef";

    [Fact]
    public async Task Ready_revision_is_cached_and_second_read_skips_revision_query()
    {
        var job = Job("Ready", 1);
        var repo = new Repository(job, Revision(job.Id, 1, "Ready"));
        var cache = new MemoryRevisionCache();
        var service = new ScoreService(repo, new Storage(), revisionCache: cache);

        var first = await service.RevisionAsync(job.Id, 1, Token, CancellationToken.None);
        var second = await service.RevisionAsync(job.Id, 1, Token, CancellationToken.None);

        Assert.Same(first, second);
        Assert.Equal(1, repo.RevisionReads);
        Assert.Equal(1, cache.Writes);
        Assert.Equal(2, cache.Reads);
        Assert.Equal("Ready", cache.Items[(job.Id, 1)].State);
    }

    [Fact]
    public async Task Queued_revision_is_not_cached()
    {
        var job = Job("Ready", 1);
        var repo = new Repository(job, Revision(job.Id, 1, "Queued"));
        var cache = new MemoryRevisionCache();
        var service = new ScoreService(repo, new Storage(), revisionCache: cache);

        var first = await service.RevisionAsync(job.Id, 1, Token, CancellationToken.None);
        var second = await service.RevisionAsync(job.Id, 1, Token, CancellationToken.None);

        Assert.Equal("Queued", first.State);
        Assert.Equal("Queued", second.State);
        Assert.Equal(2, repo.RevisionReads);
        Assert.Equal(0, cache.Writes);
        Assert.Empty(cache.Items);
    }

    [Fact]
    public async Task Cache_hit_does_not_bypass_token_authorization()
    {
        var job = Job("Ready", 1);
        var repo = new Repository(job, Revision(job.Id, 1, "Ready"));
        var cache = new MemoryRevisionCache();
        cache.Items[(job.Id, 1)] = new RevisionView(1, "Ready", Snapshot(), null);
        var service = new ScoreService(repo, new Storage(), revisionCache: cache);

        var error = await Assert.ThrowsAsync<RequestFailure>(() => service.RevisionAsync(job.Id, 1, new string('f', 32), CancellationToken.None));

        Assert.Equal(404, error.Status);
        Assert.Equal("not-found", error.Code);
        Assert.Equal(0, cache.Reads);
        Assert.Equal(0, repo.RevisionReads);
    }

    [Fact]
    public async Task Multi_page_parent_revision_is_rejected_before_cache_lookup()
    {
        var job = Job("Ready", 1);
        job.PageCount = 2;
        var repo = new Repository(job, Revision(job.Id, 1, "Ready"));
        var cache = new MemoryRevisionCache();
        cache.Items[(job.Id, 1)] = new RevisionView(1, "Ready", Snapshot(), null);
        var service = new ScoreService(repo, new Storage(), revisionCache: cache);

        var error = await Assert.ThrowsAsync<RequestFailure>(() => service.RevisionAsync(job.Id, 1, Token, CancellationToken.None));

        Assert.Equal(400, error.Status);
        Assert.Equal("select-page", error.Code);
        Assert.Equal(0, cache.Reads);
    }

    private static ScoreJob Job(string state, int revision) => new()
    {
        Id = Guid.NewGuid(),
        TokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Token))),
        State = state,
        CurrentRevision = revision,
    };

    private static ScoreRevision Revision(Guid jobId, int version, string state) => new()
    {
        JobId = jobId, Version = version, State = state, Snapshot = ScoreJson.Write(Snapshot())
    };

    private static ScoreSnapshot Snapshot() => new(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC, [], [], AnnotationStyle.Default);

    private sealed class Storage : IScoreStorage
    {
        public string JobDirectory(Guid id) => throw new NotSupportedException();
        public Task<(string Extension, string Hash)> SaveSourceAsync(Guid id, Stream stream, string filename, CancellationToken ct) => throw new NotSupportedException();
        public void DiscardSource(Guid id, string extension) { }
    }

    private sealed class MemoryRevisionCache : IRevisionCache
    {
        public Dictionary<(Guid JobId, int Version), RevisionView> Items { get; } = [];
        public int Reads { get; private set; }
        public int Writes { get; private set; }

        public Task<RevisionView?> GetAsync(Guid jobId, int version, CancellationToken ct)
        {
            Reads++;
            return Task.FromResult(Items.TryGetValue((jobId, version), out var value) ? value : null);
        }

        public Task SetAsync(Guid jobId, int version, RevisionView revision, CancellationToken ct)
        {
            Writes++;
            Items[(jobId, version)] = revision;
            return Task.CompletedTask;
        }
    }

    private sealed class Repository(ScoreJob job, params ScoreRevision[] revisions) : IScoreRepository
    {
        public int RevisionReads { get; private set; }

        public Task<ScoreJob?> FindJobAsync(Guid id, CancellationToken ct) => Task.FromResult<ScoreJob?>(job.Id == id ? job : null);
        public Task<ScoreJob?> FindRequestAsync(string hash, CancellationToken ct) => Task.FromResult<ScoreJob?>(null);
        public Task<ScoreRevision?> FindRevisionAsync(Guid id, int version, CancellationToken ct)
        {
            RevisionReads++;
            return Task.FromResult(revisions.SingleOrDefault(r => r.JobId == id && r.Version == version));
        }
        public Task<ScoreJob[]> FindPagesAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<ScoreJob>());
        public Task<PageJobView[]> PageViewsAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<PageJobView>());
        public void Add(ScoreJob value) { }
        public void Add(ScoreRevision revision) { }
        public Task SaveAsync(CancellationToken ct) => Task.CompletedTask;
        public void Clear() { }
    }
}
