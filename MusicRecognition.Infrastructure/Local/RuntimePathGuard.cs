namespace MusicRecognition.Infrastructure.Local;

// local runtime.json 的路径边界检查：受管组件必须落在 runtime 根内，
// 只有用户显式选择的已有 Audiveris 安装可以位于 runtime 根之外。
public static class RuntimePathGuard
{
    public static bool IsWithin(string? path, string? root)
    {
        if (string.IsNullOrWhiteSpace(path) || string.IsNullOrWhiteSpace(root)) return false;
        try
        {
            var child = Path.GetFullPath(path);
            var parent = Path.GetFullPath(root)
                .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (!Path.IsPathFullyQualified(child)) return false;
            var prefix = parent + Path.DirectorySeparatorChar;
            return child.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return false;
        }
    }

    public static string? Sha256(string? path)
    {
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) return null;
        try
        {
            using var stream = File.OpenRead(path);
            return Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(stream)).ToLowerInvariant();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return null;
        }
    }

    public static bool IsExternalEngine(string? source) =>
        string.Equals(source, "existing", StringComparison.OrdinalIgnoreCase);
}
