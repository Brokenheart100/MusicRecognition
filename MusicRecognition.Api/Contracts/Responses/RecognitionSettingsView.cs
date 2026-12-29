namespace MusicRecognition.Api.Contracts.Responses;

// 回给浏览器的谱号模型设置；这里只有“有没有密钥”，绝不回传密钥本身。
// LocalOnly 固定为 true，表示这个接口只允许运行 API 的本机管理。
public sealed record RecognitionSettingsView(
    bool Enabled,
    string BaseUrl,
    string Model,
    bool HasApiKey,
    string Session,
    bool LocalOnly,
    bool ScanMissedClefs,
    bool AuxiliaryNoteScan);
