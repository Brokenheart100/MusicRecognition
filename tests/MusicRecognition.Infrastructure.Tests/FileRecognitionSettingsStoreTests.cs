using Microsoft.Extensions.Logging.Abstractions;
using MusicRecognition.Application.Models;
using MusicRecognition.Infrastructure.Configuration;
using Xunit;

public sealed class FileRecognitionSettingsStoreTests
{
    // 设置文件应该能往返保存；派生字段只用于内存判断，不写进 JSON。
    [Fact]
    public async Task Saves_and_reads_settings_without_derived_properties()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-settings-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new FileRecognitionSettingsStore(
                new RecognitionOptions { DataRoot = root },
                NullLogger<FileRecognitionSettingsStore>.Instance);

            Assert.Null(await store.ReadAsync());
            var saved = new RecognitionSettings(true, "https://example.com/v1", "secret-key", "glm-test", "local");
            await store.SaveAsync(saved);

            var loaded = await store.ReadAsync();
            Assert.NotNull(loaded);
            Assert.Equal(saved, loaded);
            Assert.True(loaded!.HasApiKey);
            Assert.True(loaded.IsComplete);

            var json = await File.ReadAllTextAsync(store.SettingsPath);
            Assert.DoesNotContain("hasApiKey", json);
            Assert.DoesNotContain("isComplete", json);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    // 文件损坏时当作“未配置”，让 Worker 退回环境变量，而不是整个识别流程失败。
    [Fact]
    public async Task Corrupt_file_is_treated_as_unconfigured()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-settings-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new FileRecognitionSettingsStore(
                new RecognitionOptions { DataRoot = root },
                NullLogger<FileRecognitionSettingsStore>.Instance);
            Directory.CreateDirectory(Path.GetDirectoryName(store.SettingsPath)!);
            await File.WriteAllTextAsync(store.SettingsPath, "{ not json");

            Assert.Null(await store.ReadAsync());
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }
}
