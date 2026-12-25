using System.Security.Cryptography;
using System.Text;
using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using Xunit;

public sealed class ScoreServiceUnannotatedCountTests : IDisposable
{
    private const string Token = "0123456789abcdef0123456789abcdef";
    private readonly string root = Directory.CreateTempSubdirectory("mr-unannotated-").FullName;

    public void Dispose()
    {
        try { Directory.Delete(root, true); }
        catch (IOException) { }
    }

    [Fact]
    public async Task Unannotated_count_adds_missing_heads_unrecognized_heads_and_pending_placements()
    {
        var parent = Parent(5);
        var view = await GetAsync(parent,
            (Page(1, "Ready", "Ready", 470), """{"headCount":500,"manualPlacementRequired":0,"hidden":0,"engineWarnings":["clef-missing:measure=6;staff=1;kind=bass;confirmed=0;skipped=30"]}"""),
            (Page(2, "Ready", "Ready", 10), """{"headCount":10,"manualPlacementRequired":4,"hidden":0,"engineWarnings":[]}"""),
            (Page(3, "Ready", "Ready", 537), """{"headCount":537,"manualPlacementRequired":0,"hidden":0,"engineWarnings":["unrecognized-head:42"]}"""),
            // 隐藏是用户主动选择，不计入未标识；所有音符都已有位置时为 0。
            (Page(4, "Ready", "Ready", 10), """{"headCount":10,"manualPlacementRequired":0,"hidden":2,"engineWarnings":[]}"""),
            // 旧版体检报告可能把同一段被跳过的符头记两次（skipped=76）；按 headCount 与快照音符差额只算 38。
            (Page(5, "Ready", "Ready", 361), """{"headCount":399,"manualPlacementRequired":0,"hidden":0,"engineWarnings":["clef-missing:measure=3;skipped=38","clef-missing:measure=8;skipped=38"]}"""));

        Assert.Equal("Ready", view.State);
        Assert.NotNull(view.Pages);
        Assert.Equal([30, 4, 42, 0, 38], view.Pages!.Select(page => page.UnannotatedCount));
        Assert.Equal([470, 10, 537, 10, 361], view.Pages!.Select(page => page.NoteCount));
    }

    [Fact]
    public async Task Unannotated_count_is_unknown_until_the_current_revision_has_usable_layout_metrics()
    {
        var parent = Parent(4);
        var view = await GetAsync(parent,
            // 识别完成、排版还在排队：当前修订还没有指标。
            (Page(1, "Ready", "Queued", 10), null),
            // 排版失败：没有指标，不能当成 0。
            (Page(2, "Ready", "Failed", 10), null),
            // 排版已就绪但指标文件缺失（例如历史清理）：未知。
            (Page(3, "Ready", "Ready", 10), null),
            // 损坏的指标文件不能拖垮任务轮询，按未知处理。
            (Page(4, "Ready", "Ready", 10), "{not-json"));

        Assert.NotNull(view.Pages);
        Assert.All(view.Pages!, page => Assert.Null(page.UnannotatedCount));
    }

    private async Task<JobView> GetAsync(ScoreJob parent, params (PageJobView Page, string? Metrics)[] pages)
    {
        foreach (var (page, metrics) in pages)
        {
            if (metrics is null) continue;
            var directory = Path.Combine(root, page.Id.ToString("N"), "revisions", page.CurrentRevision.ToString());
            Directory.CreateDirectory(directory);
            await File.WriteAllTextAsync(Path.Combine(directory, "metrics.json"), metrics);
        }
        var service = new ScoreService(new Repository(parent, pages.Select(page => page.Page).ToArray()), new Storage(root));
        return await service.GetAsync(parent.Id, Token, CancellationToken.None);
    }

    private static ScoreJob Parent(int pageCount) => new()
    {
        Id = Guid.NewGuid(),
        TokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Token))),
        FileName = "book.pdf",
        Extension = ".pdf",
        PageCount = pageCount,
        PagesPrepared = true,
        State = "Processing",
    };

    private static PageJobView Page(int number, string state, string exportState, int noteCount)
        => new(number, Guid.NewGuid(), state, noteCount > 0 ? 1 : 0, null, exportState, noteCount);

    private sealed class Repository(ScoreJob parent, PageJobView[] pages) : IScoreRepository
    {
        public Task<ScoreJob?> FindJobAsync(Guid id, CancellationToken ct) => Task.FromResult<ScoreJob?>(id == parent.Id ? parent : null);
        public Task<ScoreJob?> FindRequestAsync(string hash, CancellationToken ct) => Task.FromResult<ScoreJob?>(null);
        public Task<ScoreRevision?> FindRevisionAsync(Guid id, int version, CancellationToken ct) => Task.FromResult<ScoreRevision?>(null);
        public Task<ScoreJob[]> FindPagesAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<ScoreJob>());
        public Task<PageJobView[]> PageViewsAsync(Guid parentId, CancellationToken ct) => Task.FromResult(pages);
        public void Add(ScoreJob job) { }
        public void Add(ScoreRevision revision) { }
        public Task SaveAsync(CancellationToken ct) => Task.CompletedTask;
        public void Clear() { }
    }

    private sealed class Storage(string root) : IScoreStorage
    {
        public string JobDirectory(Guid id) => Path.Combine(root, id.ToString("N"));
        public Task<(string Extension, string Hash)> SaveSourceAsync(Guid id, Stream stream, string filename, CancellationToken ct) => throw new NotSupportedException();
        public void DiscardSource(Guid id, string extension) => throw new NotSupportedException();
    }
}
