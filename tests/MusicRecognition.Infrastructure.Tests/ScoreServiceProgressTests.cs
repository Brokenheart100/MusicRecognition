using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using Xunit;

public sealed class ScoreServiceProgressTests : IDisposable
{
    private const string Token = "0123456789abcdef0123456789abcdef";
    private readonly string root = Directory.CreateTempSubdirectory("mr-progress-").FullName;

    public void Dispose()
    {
        try { Directory.Delete(root, true); }
        catch (IOException) { }
    }

    [Fact]
    public async Task Running_pages_expose_recognition_and_layout_progress_from_their_current_files()
    {
        var parent = Job("Processing", pageCount: 3);
        var recognizing = Page(1, "Processing", null, currentRevision: 0);
        var layingOut = Page(2, "Ready", "Processing", currentRevision: 2);
        var finished = Page(3, "Ready", "Ready", currentRevision: 1);
        await WriteProgress(recognizing.Id, JobProgressFiles.Recognition, 37);
        await WriteProgress(layingOut.Id, JobProgressFiles.Layout(2), 64);
        // 旧修订的排版进度不能串到当前修订。
        await WriteProgress(layingOut.Id, JobProgressFiles.Layout(1), 11);
        await WriteProgress(finished.Id, JobProgressFiles.Recognition, 88);
        await WriteProgress(finished.Id, JobProgressFiles.Layout(1), 77);

        var view = await GetAsync(parent, recognizing, layingOut, finished);

        Assert.NotNull(view.Pages);
        Assert.Equal(37, view.Pages![0].RecognitionProgress);
        Assert.Null(view.Pages[0].LayoutProgress);
        Assert.Null(view.Pages[1].RecognitionProgress);
        Assert.Equal(64, view.Pages[1].LayoutProgress);
        // 已完成/未运行阶段不返回运行中的进度；由前端按状态显示 0% 或 100%。
        Assert.Null(view.Pages[2].RecognitionProgress);
        Assert.Null(view.Pages[2].LayoutProgress);
    }

    [Fact]
    public async Task Missing_corrupt_or_out_of_range_progress_is_unknown_and_never_breaks_polling()
    {
        var parent = Job("Processing", pageCount: 3);
        var missing = Page(1, "Processing", null, currentRevision: 0);
        var corrupt = Page(2, "Processing", null, currentRevision: 0);
        var outOfRange = Page(3, "Cancelling", null, currentRevision: 0);
        Directory.CreateDirectory(Path.Combine(root, corrupt.Id.ToString("N")));
        await File.WriteAllTextAsync(Path.Combine(root, corrupt.Id.ToString("N"), JobProgressFiles.Recognition), "{not-json");
        await WriteProgress(outOfRange.Id, JobProgressFiles.Recognition, 150);

        var view = await GetAsync(parent, missing, corrupt, outOfRange);

        Assert.Null(view.Pages![0].RecognitionProgress);
        Assert.Null(view.Pages[1].RecognitionProgress);
        // 运行中的进度封顶 99；100 只由 Ready 状态表达。
        Assert.Equal(99, view.Pages[2].RecognitionProgress);
    }

    [Fact]
    public async Task Single_page_job_exposes_progress_on_top_level_view()
    {
        var job = Job("Processing", pageCount: 1);
        await WriteProgress(job.Id, JobProgressFiles.Recognition, 45);

        var running = await GetAsync(job);
        Assert.Equal("Processing", running.State);
        Assert.Equal(45, running.RecognitionProgress);
        Assert.Null(running.LayoutProgress);

        // 识别完成、当前修订正在排版：识别进度清空，只返回当前修订的排版进度。
        job.State = "Ready"; job.CurrentRevision = 2;
        await WriteProgress(job.Id, JobProgressFiles.Layout(2), 72);
        await WriteProgress(job.Id, JobProgressFiles.Layout(1), 12);
        var layingOut = await GetAsync(job);
        Assert.Null(layingOut.RecognitionProgress);
        Assert.Equal(72, layingOut.LayoutProgress);
    }

    private async Task WriteProgress(Guid id, string fileName, int percent)
    {
        var directory = Path.Combine(root, id.ToString("N"));
        Directory.CreateDirectory(directory);
        await File.WriteAllTextAsync(Path.Combine(directory, fileName), JsonSerializer.Serialize(new { percent, stage = "test" }));
    }

    private async Task<JobView> GetAsync(ScoreJob job, params PageJobView[] pages)
    {
        var service = new ScoreService(new Repository(job, pages), new Storage(root));
        return await service.GetAsync(job.Id, Token, CancellationToken.None);
    }

    private static ScoreJob Job(string state, int pageCount) => new()
    {
        Id = Guid.NewGuid(),
        TokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Token))),
        FileName = "book.pdf",
        Extension = ".pdf",
        PageCount = pageCount,
        PagesPrepared = true,
        State = state,
    };

    private static PageJobView Page(int number, string state, string? exportState, int currentRevision)
        => new(number, Guid.NewGuid(), state, currentRevision, null, exportState);

    private sealed class Repository(ScoreJob job, PageJobView[] pages) : IScoreRepository
    {
        public Task<ScoreJob?> FindJobAsync(Guid id, CancellationToken ct) => Task.FromResult<ScoreJob?>(id == job.Id ? job : null);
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
