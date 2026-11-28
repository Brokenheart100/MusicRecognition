namespace MusicRecognition.Api.Contracts.Requests;

// 浏览器保存谱号模型设置时提交的内容。
// ApiKey 为空表示“沿用已保存的密钥”；只有 ClearApiKey=true 时才真正删除密钥。
// BaseUrl/Model/Session 为 null 表示不修改；传空字符串表示清空该字段。
public sealed record RecognitionSettingsUpdate(
    bool Enabled,
    string? BaseUrl = null,
    string? Model = null,
    string? ApiKey = null,
    bool ClearApiKey = false,
    string? Session = null);
