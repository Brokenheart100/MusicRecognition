using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Models;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Recognition;

namespace MusicRecognition.Agent;

// 把服务器任务适配成本地 ToolEngine 的输入：先下载到任务目录，再识别、渲染，最后交给上传阶段。
public sealed class LocalEngineHost(ToolEngine engine, RecognitionOptions options, LocalScoreRepository repository)
{
    public string PathFor(Guid taskId, string relative) => Path.Combine(options.DataRoot, taskId.ToString("N"), relative);

    public async Task<ScoreSnapshot> ProcessAsync(AgentTaskManifest manifest, string sourcePath, CancellationToken ct)
    {
        var id = manifest.TaskId;
        var directory = Path.Combine(options.DataRoot, id.ToString("N"));
        if (Directory.Exists(directory)) Directory.Delete(directory, recursive: true);
        Directory.CreateDirectory(directory);
        var extension = NormalizeExtension(manifest.Extension);
        File.Copy(sourcePath, Path.Combine(directory, "source" + extension), overwrite: true);
        repository.Track(manifest);
        var preprocessing = Enum.TryParse<PreprocessingMode>(manifest.Preprocessing, true, out var mode) ? mode : PreprocessingMode.None;
        var musicFamily = Enum.TryParse<MusicFontFamily>(manifest.MusicFamily, true, out var family) ? family : MusicFontFamily.Auto;
        var engineKind = AgentEngineKinds.Parse(manifest.EngineKind);
        var snapshot = await engine.RecognizeAsync(id, extension, ct, preprocessing, engineKind, musicFamily);
        await engine.RenderAsync(id, 1, extension, snapshot, ct);
        return snapshot;
    }

    private static string NormalizeExtension(string extension) =>
        extension.StartsWith('.') ? extension.ToLowerInvariant() : "." + extension.ToLowerInvariant();
}

// ToolEngine 的诊断上下文需要当前任务；本地 Agent 一次只跑一个任务，用单槽仓储即可。
public sealed class LocalScoreRepository : IScoreRepository
{
    private ScoreJob? current;
    public void Track(AgentTaskManifest manifest)
    {
        current = new ScoreJob
        {
            Id = manifest.TaskId,
            FileName = manifest.FileName,
            Extension = manifest.Extension,
            FileHash = manifest.Source.Sha256,
            Preprocessing = Enum.TryParse<PreprocessingMode>(manifest.Preprocessing, true, out var mode) ? mode : PreprocessingMode.None,
            Engine = AgentEngineKinds.Parse(manifest.EngineKind),
            MusicFamily = Enum.TryParse<MusicFontFamily>(manifest.MusicFamily, true, out var family) ? family : MusicFontFamily.Auto,
            State = "Processing"
        };
    }
    public Task<ScoreJob?> FindJobAsync(Guid id, CancellationToken ct) => Task.FromResult(current?.Id == id ? current : null);
    public Task<ScoreJob?> FindRequestAsync(string hash, CancellationToken ct) => Task.FromResult<ScoreJob?>(null);
    public Task<ScoreRevision?> FindRevisionAsync(Guid id, int version, CancellationToken ct) => Task.FromResult<ScoreRevision?>(null);
    public Task<ScoreJob[]> FindPagesAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<ScoreJob>());
    public Task<PageJobView[]> PageViewsAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<PageJobView>());
    public void Add(ScoreJob job) { }
    public void Add(ScoreRevision revision) { }
    public Task SaveAsync(CancellationToken ct) => Task.CompletedTask;
    public void Clear() { }
}

public sealed class LocalSettingsStore : IRecognitionSettingsStore
{
    public Task<RecognitionSettings?> ReadAsync(CancellationToken ct = default) => Task.FromResult<RecognitionSettings?>(null);
    public Task SaveAsync(RecognitionSettings settings, CancellationToken ct = default) => Task.CompletedTask;
}
