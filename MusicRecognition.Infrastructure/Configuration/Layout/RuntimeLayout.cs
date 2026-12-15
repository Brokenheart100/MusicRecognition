namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 按用户识谱 runtime 的默认目录形状。
// runtime.json 里的实际 engine.root 可能指向某个版本目录，这里只表示默认父目录。
public sealed record RuntimeLayout(
    string RuntimeRoot,
    string ManifestPath,
    string EngineRoot,
    string AdapterClasses,
    string Python,
    string Pdftoppm,
    string Font)
{
    // 保留旧 LocalHostOptions.ResolveRuntimeRoot 的语义：
    // 留空用 %LOCALAPPDATA%/MusicRecognition/runtime，配置值相对当前目录解析。
    public static string ResolveRoot(string? runtimeRoot)
    {
        var value = string.IsNullOrWhiteSpace(runtimeRoot)
            ? LayoutPaths.GetDefaultRuntimeRoot()
            : Environment.ExpandEnvironmentVariables(runtimeRoot);
        return Path.GetFullPath(value);
    }
}
