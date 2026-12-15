using MusicRecognition.Infrastructure.Configuration.Layout;
using Xunit;

namespace MusicRecognition.Infrastructure.Tests.Configuration.Layout;

public sealed class LayoutPathsTests
{
    private static string TempPath(string name) =>
        Path.Combine(Path.GetTempPath(), "mr-layout-" + name + "-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void Normalize_trims_a_trailing_directory_separator()
    {
        var root = TempPath("trim");

        var actual = LayoutPaths.NormalizeAbsolute(root + Path.DirectorySeparatorChar);

        Assert.Equal(root, actual);
    }

    [Fact]
    public void Normalize_resolves_a_relative_path_against_the_base()
    {
        var root = TempPath("base");

        var actual = LayoutPaths.Normalize(Path.Combine("child", "..", "other"), root);

        Assert.Equal(Path.Combine(root, "other"), actual);
    }

    [Fact]
    public void Normalize_rejects_a_relative_path_without_a_base()
    {
        Assert.Throws<ArgumentException>(() => LayoutPaths.NormalizeAbsolute(Path.Combine("relative", "path")));
    }

    [Fact]
    public void Normalize_expands_environment_variables()
    {
        var variable = "MR_LAYOUT_TEST_" + Guid.NewGuid().ToString("N");
        var expected = TempPath("env");
        Environment.SetEnvironmentVariable(variable, expected);
        try
        {
            var actual = LayoutPaths.NormalizeAbsolute($"%{variable}%");

            Assert.Equal(expected, actual);
        }
        finally
        {
            Environment.SetEnvironmentVariable(variable, null);
        }
    }

    [Fact]
    public void EnsureUnderRoot_accepts_the_root_and_children()
    {
        var root = TempPath("contained");
        var child = Path.Combine(root, "app", "1.0.0");

        Assert.Equal(root, LayoutPaths.EnsureUnderRoot(root, root));
        Assert.Equal(child, LayoutPaths.EnsureUnderRoot(child, root));
    }

    [Fact]
    public void EnsureUnderRoot_rejects_a_sibling_with_a_shared_prefix()
    {
        var root = TempPath("root");
        var sibling = root + "2";

        Assert.Throws<ArgumentException>(() => LayoutPaths.EnsureUnderRoot(sibling, root));
    }

    [Fact]
    public void EnsureUnderRoot_rejects_parent_traversal()
    {
        var root = TempPath("escape");
        var outside = Path.Combine(root, "..", "outside");

        Assert.Throws<ArgumentException>(() => LayoutPaths.EnsureUnderRoot(outside, root));
    }

    [Fact]
    public void Combine_rejects_parent_traversal()
    {
        var root = TempPath("combine");

        Assert.Throws<ArgumentException>(() => LayoutPaths.Combine(root, "..", "outside"));
    }

    [Fact]
    public void Combine_returns_a_contained_path()
    {
        var root = TempPath("join");

        var actual = LayoutPaths.Combine(root, "app", "1.0.0");

        Assert.Equal(Path.Combine(root, "app", "1.0.0"), actual);
    }
}

public sealed class LayoutResolverTests
{
    private static string TempPath(string name) =>
        Path.Combine(Path.GetTempPath(), "mr-layout-" + name + "-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void ResolveInstallation_uses_versioned_app_and_install_root_data()
    {
        var root = TempPath("install");

        var layout = LayoutResolver.ResolveInstallation(root, "1.2.3");

        Assert.Equal(root, layout.InstallRoot);
        Assert.Equal(Path.Combine(root, "app"), layout.AppRoot);
        Assert.Equal(Path.Combine(root, "app", "1.2.3"), layout.VersionRoot);
        Assert.Equal(Path.Combine(root, "app", "current"), layout.CurrentPointer);
        Assert.Equal(Path.Combine(root, "app", "state.json"), layout.StatePath);
        Assert.Equal(Path.Combine(root, "local"), layout.DataRoot);
        Assert.Equal(Path.Combine(root, "bin"), layout.BinRoot);
        Assert.Equal(Path.Combine(root, "bin", "launcher.ps1"), layout.LauncherPath);
    }

    [Fact]
    public void ResolveInstallation_uses_the_per_user_default_root()
    {
        var layout = LayoutResolver.ResolveInstallation(LayoutPaths.GetDefaultInstallRoot(), "0.1.0");

        Assert.Equal(LayoutPaths.GetDefaultInstallRoot(), layout.InstallRoot);
        Assert.Equal(Path.Combine(LayoutPaths.GetDefaultInstallRoot(), "app", "0.1.0"), layout.VersionRoot);
    }

    [Fact]
    public void ResolveInstallation_rejects_a_relative_root()
    {
        Assert.Throws<ArgumentException>(() => LayoutResolver.ResolveInstallation(Path.Combine("relative", "root"), "1.2.3"));
    }

    [Fact]
    public void ResolveInstallation_rejects_the_filesystem_root()
    {
        var root = Path.GetPathRoot(Path.GetFullPath(Path.GetTempPath()))!;

        Assert.Throws<ArgumentException>(() => LayoutResolver.ResolveInstallation(root, "1.2.3"));
    }

    [Theory]
    [InlineData("")]
    [InlineData("1")]
    [InlineData("1.2")]
    [InlineData("1.2.3.4")]
    [InlineData("1.2.3-beta")]
    [InlineData("1.2.x")]
    [InlineData(" 1.2.3")]
    public void ResolveInstallation_rejects_an_invalid_version(string version)
    {
        Assert.Throws<ArgumentException>(() => LayoutResolver.ResolveInstallation(TempPath("version"), version));
    }

    [Fact]
    public void ResolveRepository_uses_scripts_runtime_scripts_and_tools()
    {
        var root = TempPath("repository");

        var layout = LayoutResolver.ResolveRepository(root);

        Assert.Equal(root, layout.Root);
        Assert.Equal(Path.Combine(root, "scripts"), layout.ScriptsRoot);
        Assert.Equal(Path.Combine(root, "scripts", "runtime"), layout.RuntimeScriptsRoot);
        Assert.Equal(Path.Combine(root, ".tools"), layout.ToolsRoot);
        Assert.Equal(Path.Combine(root, "scripts", "setup", "bootstrap-local-runtime.ps1"), layout.SetupScriptPath);
    }

    [Fact]
    public void ResolveRepository_rejects_a_relative_root()
    {
        Assert.Throws<ArgumentException>(() => LayoutResolver.ResolveRepository(Path.Combine("relative", "root")));
    }

    [Fact]
    public void ResolveRuntime_uses_the_bootstrap_directory_shape()
    {
        var root = TempPath("runtime");

        var layout = LayoutResolver.ResolveRuntime(root);

        Assert.Equal(root, layout.RuntimeRoot);
        Assert.Equal(Path.Combine(root, "runtime.json"), layout.ManifestPath);
        Assert.Equal(Path.Combine(root, "engines", "audiveris"), layout.EngineRoot);
        Assert.Equal(Path.Combine(root, "adapter", "classes"), layout.AdapterClasses);
        Assert.Equal(Path.Combine(root, "python", OperatingSystem.IsWindows() ? "Scripts" : "bin", OperatingSystem.IsWindows() ? "python.exe" : "python3"), layout.Python);
        Assert.Equal(Path.Combine(root, "poppler", "bin", OperatingSystem.IsWindows() ? "pdftoppm.exe" : "pdftoppm"), layout.Pdftoppm);
        Assert.Equal(Path.Combine(root, "fonts", "seguisym.ttf"), layout.Font);
    }

    [Fact]
    public void ResolveRuntime_rejects_a_relative_root()
    {
        Assert.Throws<ArgumentException>(() => LayoutResolver.ResolveRuntime(Path.Combine("relative", "root")));
    }
}
