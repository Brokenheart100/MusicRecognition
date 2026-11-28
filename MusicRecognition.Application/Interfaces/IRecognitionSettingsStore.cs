using MusicRecognition.Application.Models;

namespace MusicRecognition.Application.Interfaces;

// 谱号模型设置的读写端口。
// API 用它保存设置，Worker 用它读取设置；具体放在 JSON 文件还是数据库由外层决定。
// 没有保存过设置时返回 null，调用方继续沿用环境变量，保持旧部署方式可用。
public interface IRecognitionSettingsStore
{
    Task<RecognitionSettings?> ReadAsync(CancellationToken ct = default);
    Task SaveAsync(RecognitionSettings settings, CancellationToken ct = default);
}
