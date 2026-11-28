using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Models;

// 测试用的空设置仓库：永远返回 null，让 ToolEngine 走环境变量兼容路径。
internal sealed class NullRecognitionSettingsStore : IRecognitionSettingsStore
{
    public Task<RecognitionSettings?> ReadAsync(CancellationToken ct = default) => Task.FromResult<RecognitionSettings?>(null);
    public Task SaveAsync(RecognitionSettings settings, CancellationToken ct = default) => Task.CompletedTask;
}
