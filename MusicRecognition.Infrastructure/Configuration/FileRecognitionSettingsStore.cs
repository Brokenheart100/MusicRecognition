using System.Text.Json;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Models;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Infrastructure.Diagnostics;

namespace MusicRecognition.Infrastructure.Configuration;

// 把谱号模型设置保存到数据目录下的 settings/recognition.json。
// API 和 Worker 共用同一个 DataRoot，所以 Worker 每次识别前都能读到最新设置。
// 文件里有 API 密钥：只允许本机管理接口写入，Unix 上再收紧成仅当前用户可读写。
public sealed class FileRecognitionSettingsStore(RecognitionOptions options, ILogger<FileRecognitionSettingsStore> logger) : IRecognitionSettingsStore
{
    // 设置文件固定放在数据根目录，和任务目录分开，误清理任务时不会丢配置。
    public string SettingsPath => Path.Combine(Path.GetFullPath(options.DataRoot), "settings", "recognition.json");

    // 读取设置；文件不存在或内容坏掉时当作“未配置”，不让 Worker 因设置文件损坏而无法识别。
    // 返回 null 表示继续使用环境变量，这是旧部署方式的兼容路径。
    public async Task<RecognitionSettings?> ReadAsync(CancellationToken ct = default)
    {
        var path = SettingsPath;
        if (!File.Exists(path)) return null;
        try
        {
            var json = await File.ReadAllTextAsync(path, ct);
            return JsonSerializer.Deserialize<RecognitionSettings>(json, ScoreJson.Options);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
        {
            // 只记录文件名和异常类型，不把可能包含密钥的文件内容写进日志。
            logger.LogWarning("读取谱号模型设置失败，继续使用环境变量（文件 {SettingsPath}，异常 {ExceptionDetail}）",
                LogRedaction.Path(path, options.DataRoot), LogRedaction.Exception(e, options.DataRoot));
            return null;
        }
    }

    // 原子写入：先写临时文件，再替换正式文件，避免 Worker 读到写了一半的 JSON。
    public async Task SaveAsync(RecognitionSettings settings, CancellationToken ct = default)
    {
        var path = SettingsPath;
        var directory = Path.GetDirectoryName(path)!;
        Directory.CreateDirectory(directory);
        var temporary = path + ".tmp";
        // 临时文件也限制权限，避免替换前短暂出现一个所有人可读的密钥文件。
        await using (var stream = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            await JsonSerializer.SerializeAsync(stream, settings, ScoreJson.Options, ct);
            await stream.FlushAsync(ct);
        }
        RestrictToCurrentUser(temporary);
        File.Move(temporary, path, true);
        RestrictToCurrentUser(path);
        logger.LogInformation("💾 谱号模型设置已保存（启用 {Enabled}，接口 {BaseUrl}，模型 {Model}）", settings.Enabled, settings.BaseUrl, settings.Model);
    }

    // Unix 上把文件权限收到 600（只有当前用户能读写）；Windows 没有对应的简单模式，交给目录权限。
    private static void RestrictToCurrentUser(string path)
    {
        if (OperatingSystem.IsWindows()) return;
        try { File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or PlatformNotSupportedException) { }
    }
}
