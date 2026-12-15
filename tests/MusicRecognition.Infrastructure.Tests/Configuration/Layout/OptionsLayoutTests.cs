using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Configuration.Layout;
using Xunit;

namespace MusicRecognition.Infrastructure.Tests.Configuration.Layout;

public sealed class RecognitionOptionsTests
{
    private static string RepositoryRoot => Path.Combine(Path.GetTempPath(), "mr-recognition-options");

    private static string Executable(string name) => OperatingSystem.IsWindows() ? name + ".exe" : name;

    [Fact]
    public void Default_paths_match_the_repository_tools_layout()
    {
        var root = RepositoryRoot;
        var options = new RecognitionOptions { RepositoryRoot = root };

        Assert.Equal(Path.Combine(root, ".tools", "poppler", "bin", Executable("pdftoppm")), options.PdftoppmPath);
        Assert.Equal(Path.Combine(root, ".tools", "audiveris", "Audiveris"), options.AudiverisPath);
        Assert.Equal(Path.Combine(root, ".tools", "poc-classes"), options.AdapterClassesPath);
        Assert.Equal(Path.Combine(options.AudiverisPath, "runtime", "bin", Executable("java")), options.JavaPath);
        Assert.Equal(Path.Combine(options.AdapterClassesPath, "musicrecognition", "poc", "ExportNotes.class"), options.AdapterClassPath);
    }

    [Fact]
    public void Relative_overrides_resolve_against_the_repository_root()
    {
        var root = RepositoryRoot;
        var options = new RecognitionOptions
        {
            RepositoryRoot = root,
            Pdftoppm = Path.Combine("tools", Executable("pdftoppm")),
            AudiverisRoot = Path.Combine("engine", "audiveris"),
            AdapterClasses = Path.Combine("adapter", "classes")
        };

        Assert.Equal(Path.GetFullPath(options.Pdftoppm, root), options.PdftoppmPath);
        Assert.Equal(Path.GetFullPath(options.AudiverisRoot, root), options.AudiverisPath);
        Assert.Equal(Path.GetFullPath(options.AdapterClasses, root), options.AdapterClassesPath);
    }

    [Fact]
    public void Absolute_overrides_are_kept()
    {
        var root = RepositoryRoot;
        var absolute = Path.Combine(root, "absolute", Executable("pdftoppm"));
        var options = new RecognitionOptions { RepositoryRoot = root, Pdftoppm = absolute };

        Assert.Equal(Path.GetFullPath(absolute), options.PdftoppmPath);
    }

    [Fact]
    public void Empty_repository_root_keeps_the_legacy_relative_defaults()
    {
        var options = new RecognitionOptions();

        Assert.Equal(Path.Combine("", ".tools", "poppler", "bin", Executable("pdftoppm")), options.PdftoppmPath);
        Assert.Equal(Path.Combine("", ".tools", "audiveris", "Audiveris"), options.AudiverisPath);
        Assert.Equal(Path.Combine("", ".tools", "poc-classes"), options.AdapterClassesPath);
        Assert.Equal(Path.Combine(options.AudiverisPath, "runtime", "bin", Executable("java")), options.JavaPath);
        Assert.Equal(Path.Combine(options.AdapterClassesPath, "musicrecognition", "poc", "ExportNotes.class"), options.AdapterClassPath);
    }
}

public sealed class LocalHostOptionsTests
{
    private static string RepositoryRoot => Path.Combine(Path.GetTempPath(), "mr-local-host-options");

    [Fact]
    public void Default_runtime_root_is_under_local_app_data()
    {
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var options = new LocalHostOptions();

        Assert.Equal(Path.GetFullPath(Path.Combine(localAppData, "MusicRecognition", "runtime")), options.ResolveRuntimeRoot());
    }

    [Fact]
    public void Relative_runtime_root_resolves_against_the_current_directory()
    {
        var relative = Path.Combine("relative", "runtime");
        var options = new LocalHostOptions { RuntimeRoot = relative };

        Assert.Equal(Path.GetFullPath(relative), options.ResolveRuntimeRoot());
    }

    [Fact]
    public void Default_setup_script_uses_the_repository_scripts_directory()
    {
        var root = RepositoryRoot;
        var options = new LocalHostOptions();

        Assert.Equal(Path.Combine(root, "scripts", "setup", "bootstrap-local-runtime.ps1"), options.ResolveSetupScript(root));
    }

    [Fact]
    public void Relative_setup_script_resolves_against_the_repository_root()
    {
        var root = RepositoryRoot;
        var relative = Path.Combine("custom", "setup.ps1");
        var options = new LocalHostOptions { SetupScript = relative };

        Assert.Equal(Path.GetFullPath(relative, root), options.ResolveSetupScript(root));
    }

    [Fact]
    public void Absolute_setup_script_is_kept()
    {
        var root = RepositoryRoot;
        var absolute = Path.Combine(root, "custom", "setup.ps1");
        var options = new LocalHostOptions { SetupScript = absolute };

        Assert.Equal(Path.GetFullPath(absolute), options.ResolveSetupScript(root));
    }
}
