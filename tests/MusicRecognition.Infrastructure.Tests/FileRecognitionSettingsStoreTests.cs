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

    // 漏认扫描开关随设置文件往返保存，并且只有复核启用、接口配置完整时才生效。
    [Fact]
    public async Task Saves_and_reads_missed_clef_scan_flag()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-settings-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new FileRecognitionSettingsStore(
                new RecognitionOptions { DataRoot = root },
                NullLogger<FileRecognitionSettingsStore>.Instance);
            var saved = new RecognitionSettings(true, "https://example.com/v1", "secret-key", "glm-test", "local", true);
            await store.SaveAsync(saved);

            var loaded = await store.ReadAsync();
            Assert.Equal(saved, loaded);
            Assert.True(loaded!.ScanMissedClefs);
            Assert.True(loaded.ScanMissedClefsActive);
            var json = await File.ReadAllTextAsync(store.SettingsPath);
            Assert.Contains("\"scanMissedClefs\":true", json);

            Assert.False(new RecognitionSettings(false, "https://example.com/v1", "secret-key", "glm-test", "local", true).ScanMissedClefsActive);
            Assert.False(new RecognitionSettings(true, "https://example.com/v1", "", "glm-test", "local", true).ScanMissedClefsActive);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    // 旧版本保存的文件没有 scanMissedClefs 字段，读取时必须默认关闭而不是报错或误开。
    [Fact]
    public async Task Legacy_settings_without_scan_flag_default_to_disabled()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-settings-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new FileRecognitionSettingsStore(
                new RecognitionOptions { DataRoot = root },
                NullLogger<FileRecognitionSettingsStore>.Instance);
            Directory.CreateDirectory(Path.GetDirectoryName(store.SettingsPath)!);
            await File.WriteAllTextAsync(store.SettingsPath,
                "{\"enabled\":true,\"baseUrl\":\"https://example.com/v1\",\"apiKey\":\"secret-key\",\"model\":\"glm-test\",\"session\":\"local\"}");

            var loaded = await store.ReadAsync();
            Assert.NotNull(loaded);
            Assert.False(loaded!.ScanMissedClefs);
            Assert.False(loaded.AuxiliaryNoteScan);
            Assert.True(loaded.IsComplete);
            Assert.False(loaded.ScanMissedClefsActive);
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    // 辅助漏音扫描独立于模型复核，随设置文件往返；旧设置文件缺少该字段时默认关闭。
    [Fact]
    public async Task Saves_and_reads_auxiliary_note_scan_flag()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-settings-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new FileRecognitionSettingsStore(
                new RecognitionOptions { DataRoot = root },
                NullLogger<FileRecognitionSettingsStore>.Instance);
            var saved = new RecognitionSettings(false, "", "", "", "", false, true);
            await store.SaveAsync(saved);

            var loaded = await store.ReadAsync();
            Assert.Equal(saved, loaded);
            Assert.True(loaded!.AuxiliaryNoteScan);
            Assert.False(loaded.ScanMissedClefs);
            Assert.False(loaded.IsComplete);
            var json = await File.ReadAllTextAsync(store.SettingsPath);
            Assert.Contains("\"auxiliaryNoteScan\":true", json);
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
