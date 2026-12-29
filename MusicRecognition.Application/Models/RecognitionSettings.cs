using System.Text.Json.Serialization;

namespace MusicRecognition.Application.Models;

// 谱号复核和模型接口的运行设置。
// 这些值是“管理设置”，不属于某一页乐谱；识别任务每次启动 Python 前读取一次。
// ApiKey 只留在本机设置文件和浏览器提交的请求里，读取接口永远不把它回传。
public sealed record RecognitionSettings(bool Enabled, string BaseUrl, string ApiKey, string Model, string Session,
    bool ScanMissedClefs = false, bool AuxiliaryNoteScan = false)
{
    // 没有密钥时只允许关闭功能；开启时必须有完整的三项配置。
    [JsonIgnore]
    public bool HasApiKey => !string.IsNullOrWhiteSpace(ApiKey);
    [JsonIgnore]
    public bool IsComplete => Enabled && !string.IsNullOrWhiteSpace(BaseUrl) && !string.IsNullOrWhiteSpace(Model) && HasApiKey;
    // 大模型漏认扫描是模型复核的子开关：复核关闭或配置不完整时不会生效。
    [JsonIgnore]
    public bool ScanMissedClefsActive => IsComplete && ScanMissedClefs;
}
