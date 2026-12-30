using System.Globalization;
using System.Text.Json;
using MusicRecognition.Application;

namespace MusicRecognition.Infrastructure.Recognition;

// 把 Python runtime 输出的阶段进度标记写成任务目录里的 JSON 文件，供 API 轮询读取。
// 进度是 best-effort：写盘失败只应让界面退回不确定进度，绝不能影响识谱/排版本身。
internal sealed class OperationProgressWriter
{
    // 与 scripts/runtime/job_progress.py 的 PREFIX 保持一致；只在 Worker 开启时出现。
    public const string MarkerPrefix = "@@musicrecognition/progress ";
    private const int MaxRunningPercent = 99;
    private readonly string path;
    private readonly SemaphoreSlim gate = new(1, 1);
    private int current = -1;

    private OperationProgressWriter(string path) { this.path = path; }

    // 仅 recognize/render 需要展示百分比；其他动作（准备页面、合并导出等）不创建进度文件。
    public static OperationProgressWriter? TryCreate(string operation, string[] args, string directory)
    {
        var file = operation switch
        {
            "recognize" => JobProgressFiles.Recognition,
            "render" when VersionArgument(args) is { } version => JobProgressFiles.Layout(version),
            _ => null,
        };
        return file is null ? null : new OperationProgressWriter(Path.Combine(directory, file));
    }

    // 每次尝试开始前先把进度写成 0，避免上一次失败/取消留下的高百分比被当成本次进度。
    public async Task ResetAsync(CancellationToken ct = default)
    {
        await gate.WaitAsync(ct);
        try
        {
            current = 0;
            await WriteCoreAsync(0, "starting", ct);
        }
        finally { gate.Release(); }
    }

    // 解析一行 runtime 标准输出；格式不对或数值越界就当普通日志处理。
    public static bool TryParse(string line, out int percent, out string stage)
    {
        percent = 0; stage = "";
        if (line is null || !line.StartsWith(MarkerPrefix, StringComparison.Ordinal)) return false;
        try
        {
            using var document = JsonDocument.Parse(line[MarkerPrefix.Length..]);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return false;
            if (!root.TryGetProperty("percent", out var valueElement) || valueElement.ValueKind != JsonValueKind.Number || !valueElement.TryGetInt32(out var value)) return false;
            if (value < 0 || value > 100) return false;
            percent = value;
            stage = root.TryGetProperty("stage", out var stageElement) && stageElement.ValueKind == JsonValueKind.String ? stageElement.GetString() ?? "" : "";
            if (stage.Length > 64) stage = stage[..64];
            return true;
        }
        catch (JsonException) { return false; }
    }

    // 上报阶段进度：只前进不后退，运行中最高 99；重复/倒退的标记直接忽略。
    public async Task ReportAsync(int percent, string stage, CancellationToken ct = default)
    {
        var value = Math.Clamp(percent, 0, MaxRunningPercent);
        await gate.WaitAsync(ct);
        try
        {
            if (value <= current) return;
            current = value;
            await WriteCoreAsync(value, stage, ct);
        }
        finally { gate.Release(); }
    }

    // 子进程成功退出后补到 99；100 只由任务真实就绪后的状态映射给出。
    public async Task CompleteAsync(CancellationToken ct = default)
    {
        await gate.WaitAsync(ct);
        try
        {
            if (current >= MaxRunningPercent) return;
            current = MaxRunningPercent;
            await WriteCoreAsync(MaxRunningPercent, "complete", ct);
        }
        finally { gate.Release(); }
    }

    private async Task WriteCoreAsync(int percent, string stage, CancellationToken ct)
    {
        // 任务目录由存储层保证存在；这里再兜底一次，便于测试和异常恢复场景。
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            var json = JsonSerializer.Serialize(new { percent, stage, updatedAt = DateTimeOffset.UtcNow });
            await File.WriteAllTextAsync(temporary, json, ct);
            // 原子替换，API 轮询时只会读到完整的旧文件或新文件，不会读到写到一半的 JSON。
            File.Move(temporary, path, overwrite: true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or NotSupportedException)
        {
            // Progress is advisory only; recognition/render must continue even if the file cannot be updated.
        }
        finally
        {
            try { File.Delete(temporary); } catch (Exception error) when (error is IOException or UnauthorizedAccessException or NotSupportedException) { }
        }
    }

    private static int? VersionArgument(string[] args)
    {
        for (var index = 0; index + 1 < args.Length; index++)
        {
            if (args[index] == "--version" && int.TryParse(args[index + 1], NumberStyles.None, CultureInfo.InvariantCulture, out var version) && version > 0)
                return version;
        }
        return null;
    }
}
