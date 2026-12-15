namespace MusicRecognition.Infrastructure.Configuration.Layout;

// RecognitionOptions 的工具路径快照。
// 默认值仍指向仓库 .tools；显式配置值相对 RepositoryRoot 解析。
public sealed record RecognitionPaths(
    string PdftoppmPath,
    string AudiverisPath,
    string AdapterClassesPath,
    string JavaPath,
    string AdapterClassPath)
{
    public static RecognitionPaths Resolve(
        string? repositoryRoot,
        string? pdftoppm,
        string? audiverisRoot,
        string? adapterClasses)
    {
        var root = repositoryRoot ?? string.Empty;
        var pdftoppmPath = string.IsNullOrWhiteSpace(pdftoppm)
            ? Path.Combine(root, ".tools", "poppler", "bin", Executable("pdftoppm"))
            : LayoutPaths.ResolvePath(pdftoppm, root);
        var audiverisPath = string.IsNullOrWhiteSpace(audiverisRoot)
            ? Path.Combine(root, ".tools", "audiveris", "Audiveris")
            : LayoutPaths.ResolvePath(audiverisRoot, root);
        var adapterClassesPath = string.IsNullOrWhiteSpace(adapterClasses)
            ? Path.Combine(root, ".tools", "poc-classes")
            : LayoutPaths.ResolvePath(adapterClasses, root);

        return new RecognitionPaths(
            pdftoppmPath,
            audiverisPath,
            adapterClassesPath,
            Path.Combine(audiverisPath, "runtime", "bin", Executable("java")),
            Path.Combine(adapterClassesPath, "musicrecognition", "poc", "ExportNotes.class"));
    }

    private static string Executable(string name) => OperatingSystem.IsWindows() ? name + ".exe" : name;
}
