namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 路径布局的纯函数：只做展开、规范化和包含关系判断，不访问文件系统。
// 入口负责决定根目录；这里不根据目录是否存在猜测开发版或安装版。
public static class LayoutPaths
{
    private static readonly StringComparison PathComparison = OperatingSystem.IsWindows()
        ? StringComparison.OrdinalIgnoreCase
        : StringComparison.Ordinal;

    // 规范化一个必须是绝对路径的根目录；相对路径直接拒绝。
    public static string NormalizeAbsolute(string path) => Normalize(path);

    // 规范化路径；相对路径必须给出绝对 basePath，否则拒绝。
    public static string Normalize(string path, string? basePath = null)
    {
        if (string.IsNullOrWhiteSpace(path))
            throw new ArgumentException("A path is required.", nameof(path));

        var expanded = Environment.ExpandEnvironmentVariables(path.Trim());
        string fullPath;
        if (Path.IsPathFullyQualified(expanded))
        {
            fullPath = Path.GetFullPath(expanded);
        }
        else
        {
            if (string.IsNullOrWhiteSpace(basePath))
                throw new ArgumentException("A relative path requires a fully qualified base path.", nameof(path));
            fullPath = Path.GetFullPath(expanded, basePath);
        }

        return Path.TrimEndingDirectorySeparator(fullPath);
    }

    // 配置项兼容解析：保留调用方原有的 Path.GetFullPath(path, basePath) 语义。
    public static string ResolvePath(string path, string basePath)
    {
        if (string.IsNullOrWhiteSpace(path))
            throw new ArgumentException("A path is required.", nameof(path));
        var expanded = Environment.ExpandEnvironmentVariables(path.Trim());
        return Path.GetFullPath(expanded, basePath);
    }

    // 拒绝 root 之外的路径，也拒绝仅共享前缀的兄弟目录。
    public static string EnsureUnderRoot(string path, string root)
    {
        var fullPath = NormalizeAbsolute(path);
        var fullRoot = NormalizeAbsolute(root);
        if (fullPath.Equals(fullRoot, PathComparison)) return fullPath;

        var prefix = fullRoot.EndsWith(Path.DirectorySeparatorChar) || fullRoot.EndsWith(Path.AltDirectorySeparatorChar)
            ? fullRoot
            : fullRoot + Path.DirectorySeparatorChar;
        if (!fullPath.StartsWith(prefix, PathComparison))
            throw new ArgumentException($"Path '{fullPath}' must stay under '{fullRoot}'.", nameof(path));
        return fullPath;
    }

    // 在根目录下拼接并校验，任何 .. 越界都会失败。
    public static string Combine(string root, params string[] segments)
    {
        var fullRoot = NormalizeAbsolute(root);
        var combined = fullRoot;
        foreach (var segment in segments)
        {
            if (string.IsNullOrWhiteSpace(segment))
                throw new ArgumentException("A path segment is required.", nameof(segments));
            combined = Path.Combine(combined, segment);
        }
        return EnsureUnderRoot(combined, fullRoot);
    }

    public static bool IsFileSystemRoot(string path)
    {
        var fullPath = NormalizeAbsolute(path);
        var root = Path.GetPathRoot(fullPath);
        return root is not null && fullPath.Equals(Path.TrimEndingDirectorySeparator(root), PathComparison);
    }

    // 与发布脚本一致：只接受三段数字版本，例如 0.1.0。
    public static string ValidateVersion(string version)
    {
        var parts = version?.Split('.');
        if (parts is null || parts.Length != 3 || parts.Any(part => part.Length == 0 || !part.All(char.IsAsciiDigit)))
            throw new ArgumentException($"Invalid version '{version}'. Expected three numeric components such as 0.1.0.", nameof(version));
        return version!;
    }

    public static string GetLocalAppDataRoot()
    {
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (string.IsNullOrWhiteSpace(localAppData))
            throw new InvalidOperationException("Could not resolve the per-user LOCALAPPDATA directory.");
        return NormalizeAbsolute(localAppData);
    }

    public static string GetDefaultInstallRoot() => Path.Combine(GetLocalAppDataRoot(), "MusicRecognition");

    public static string GetDefaultRuntimeRoot() => Path.Combine(GetDefaultInstallRoot(), "runtime");
}
