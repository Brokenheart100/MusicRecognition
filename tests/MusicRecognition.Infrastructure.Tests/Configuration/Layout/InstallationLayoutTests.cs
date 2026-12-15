using MusicRecognition.Infrastructure.Configuration.Layout;
using Xunit;

namespace MusicRecognition.Infrastructure.Tests.Configuration.Layout;

public sealed class InstallationLayoutTests
{
    private static string TempPath(string name) =>
        Path.Combine(Path.GetTempPath(), "mr-install-" + name + "-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void Version_and_state_paths_stay_under_the_install_root()
    {
        var root = TempPath("layout");
        var layout = LayoutResolver.ResolveInstallation(root, "2.3.4");

        Assert.Equal(Path.Combine(root, "app", "2.3.4"), layout.VersionRoot);
        Assert.Equal(Path.Combine(root, "app", "current"), layout.CurrentPointer);
        Assert.Equal(Path.Combine(root, "app", "state.json"), layout.StatePath);
        Assert.Equal(Path.Combine(root, "local"), layout.DataRoot);
        Assert.Equal(Path.Combine(root, "bin", "launcher.ps1"), layout.LauncherPath);
        Assert.Equal(layout.VersionRoot, LayoutPaths.EnsureUnderRoot(layout.VersionRoot, layout.InstallRoot));
        Assert.Equal(layout.DataRoot, LayoutPaths.EnsureUnderRoot(layout.DataRoot, layout.InstallRoot));
        Assert.Equal(layout.LauncherPath, LayoutPaths.EnsureUnderRoot(layout.LauncherPath, layout.InstallRoot));
    }

    [Fact]
    public void Dot_segments_and_a_trailing_separator_are_normalized()
    {
        var root = Path.Combine(Path.GetTempPath(), "mr-install", ".");
        var expected = Path.Combine(Path.GetTempPath(), "mr-install");

        var layout = LayoutResolver.ResolveInstallation(root, "1.0.0");

        Assert.Equal(expected, layout.InstallRoot);
    }

    [Fact]
    public void Default_roots_are_under_local_app_data()
    {
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

        Assert.Equal(Path.Combine(localAppData, "MusicRecognition"), LayoutPaths.GetDefaultInstallRoot());
        Assert.Equal(Path.Combine(localAppData, "MusicRecognition", "runtime"), LayoutPaths.GetDefaultRuntimeRoot());
    }
}
