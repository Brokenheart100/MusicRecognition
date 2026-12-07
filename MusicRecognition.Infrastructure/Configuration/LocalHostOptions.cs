namespace MusicRecognition.Infrastructure.Configuration;

// 本机运行器的管理面配置，只在 API 与浏览器同机运行时开启。
// 关闭时 /api/local 系列接口直接 404，服务器部署不会暴露本机文件或安装动作。
public sealed class LocalHostOptions
{
    public bool Enabled { get; set; }
    // 本机 runtime 根目录；留空使用 %LOCALAPPDATA%/MusicRecognition/runtime。
    public string RuntimeRoot { get; set; } = "";
    // 修复/安装脚本；留空使用仓库 scripts/setup/bootstrap-local-runtime.ps1。
    public string SetupScript { get; set; } = "";
    // 使用的 PowerShell 可执行文件；Windows 上默认 pwsh。
    public string PowerShell { get; set; } = "pwsh";
    // 期望的引擎版本；与 runtime.json 不一致时状态页会提示需要修复。
    public string ExpectedEngineVersion { get; set; } = "5.11.0";
    // 可选的远程引擎清单；必须同时固定清单 SHA256，避免下载内容漂移。
    public string EngineManifestUrl { get; set; } = "";
    public string EngineManifestSha256 { get; set; } = "";

    public string ResolveRuntimeRoot()
    {
        var value = string.IsNullOrWhiteSpace(RuntimeRoot)
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MusicRecognition", "runtime")
            : Environment.ExpandEnvironmentVariables(RuntimeRoot);
        return Path.GetFullPath(value);
    }

    public string ResolveSetupScript(string repositoryRoot)
    {
        var value = string.IsNullOrWhiteSpace(SetupScript)
            ? Path.Combine(repositoryRoot, "scripts", "setup", "bootstrap-local-runtime.ps1")
            : Environment.ExpandEnvironmentVariables(SetupScript);
        return Path.GetFullPath(value, repositoryRoot);
    }
}
