namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 纯布局解析：输入根目录和版本，输出路径；不检查目录、不读状态文件。
public static class LayoutResolver
{
    public static InstallationLayout ResolveInstallation(string installRoot, string version)
    {
        var root = LayoutPaths.NormalizeAbsolute(installRoot);
        if (LayoutPaths.IsFileSystemRoot(root))
            throw new ArgumentException("The filesystem root cannot be used as an install root.", nameof(installRoot));

        LayoutPaths.ValidateVersion(version);
        var appRoot = Path.Combine(root, "app");
        return new InstallationLayout(
            root,
            appRoot,
            Path.Combine(appRoot, version),
            Path.Combine(appRoot, "current"),
            Path.Combine(appRoot, "state.json"),
            Path.Combine(root, "local"),
            Path.Combine(root, "bin", "launcher.ps1"));
    }

    public static RepositoryLayout ResolveRepository(string repositoryRoot)
    {
        var root = LayoutPaths.NormalizeAbsolute(repositoryRoot);
        return new RepositoryLayout(
            root,
            Path.Combine(root, "scripts"),
            Path.Combine(root, "scripts", "runtime"),
            Path.Combine(root, ".tools"));
    }

    public static RuntimeLayout ResolveRuntime(string runtimeRoot)
    {
        var root = LayoutPaths.NormalizeAbsolute(runtimeRoot);
        var windows = OperatingSystem.IsWindows();
        return new RuntimeLayout(
            root,
            Path.Combine(root, "runtime.json"),
            Path.Combine(root, "engines", "audiveris"),
            Path.Combine(root, "adapter", "classes"),
            Path.Combine(root, "python", windows ? "Scripts" : "bin", windows ? "python.exe" : "python3"),
            Path.Combine(root, "poppler", "bin", windows ? "pdftoppm.exe" : "pdftoppm"),
            Path.Combine(root, "fonts", "seguisym.ttf"));
    }
}
