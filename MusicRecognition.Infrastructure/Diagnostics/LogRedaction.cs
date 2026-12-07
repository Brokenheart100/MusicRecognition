using System.Text.RegularExpressions;

namespace MusicRecognition.Infrastructure.Diagnostics;

// 日志脱敏：日志里只保留相对路径、文件名或占位符，不写完整本机路径、令牌或连接串密码。
// 这个类只处理诊断文本，不参与业务判断；无法解析的路径按 <path> 处理，宁可少写细节。
public static partial class LogRedaction
{
    // 已知根目录替换成占位符后，剩余 Windows 绝对路径统一收敛成 <path>。
    [GeneratedRegex(@"(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s""'<>|]+", RegexOptions.CultureInvariant)]
    private static partial Regex WindowsPath();

    [GeneratedRegex(@"(?<![\\])\\\\[^\s""'<>|]+", RegexOptions.CultureInvariant)]
    private static partial Regex UncPath();

    // 连接串密码和常见的凭据查询参数不能进日志。
    [GeneratedRegex(@"(?i)\b(Password|Pwd)\s*=\s*[^;\s]+", RegexOptions.CultureInvariant)]
    private static partial Regex ConnectionPassword();

    [GeneratedRegex(@"(?i)\b(token|lease|enrollment|secret|api[_-]?key)\s*=\s*[^&\s]+", RegexOptions.CultureInvariant)]
    private static partial Regex SecretParameter();

    // 把路径变成相对 root 的形式；不在 root 内时只保留文件名，避免泄露用户目录。
    public static string Path(string? path, string? root = null)
    {
        if (string.IsNullOrWhiteSpace(path)) return "<none>";
        try
        {
            var full = System.IO.Path.GetFullPath(path);
            if (!string.IsNullOrWhiteSpace(root))
            {
                var basePath = System.IO.Path.GetFullPath(root)
                    .TrimEnd(System.IO.Path.DirectorySeparatorChar, System.IO.Path.AltDirectorySeparatorChar);
                var prefix = basePath + System.IO.Path.DirectorySeparatorChar;
                if (full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    return System.IO.Path.GetRelativePath(basePath, full).Replace('\\', '/');
            }
            return "<external>/" + System.IO.Path.GetFileName(full);
        }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or System.IO.PathTooLongException)
        {
            return "<invalid-path>";
        }
    }

    // 对自由文本做脱敏：先替换调用方给出的根目录，再收敛剩余绝对路径和凭据。
    public static string Text(string? text, params string?[] roots)
    {
        if (string.IsNullOrEmpty(text)) return string.Empty;
        var value = text;
        foreach (var root in roots.Where(root => !string.IsNullOrWhiteSpace(root))
                     .Select(root => System.IO.Path.GetFullPath(root!))
                     .Distinct(StringComparer.OrdinalIgnoreCase)
                     .OrderByDescending(root => root.Length))
        {
            var trimmed = root.TrimEnd(System.IO.Path.DirectorySeparatorChar, System.IO.Path.AltDirectorySeparatorChar);
            value = value.Replace(trimmed + System.IO.Path.DirectorySeparatorChar, "<root>/", StringComparison.OrdinalIgnoreCase);
            value = value.Replace(trimmed, "<root>", StringComparison.OrdinalIgnoreCase);
        }
        value = WindowsPath().Replace(value, "<path>");
        value = UncPath().Replace(value, "<path>");
        value = ConnectionPassword().Replace(value, "$1=***");
        return SecretParameter().Replace(value, "$1=***");
    }

    // 异常堆栈同样可能包含绝对路径；记录为脱敏文本，并限制长度避免刷爆日志。
    public static string Exception(Exception exception, params string?[] roots)
    {
        ArgumentNullException.ThrowIfNull(exception);
        var text = Text(exception.ToString(), roots);
        return text.Length <= 8000 ? text : text[..8000];
    }
}
