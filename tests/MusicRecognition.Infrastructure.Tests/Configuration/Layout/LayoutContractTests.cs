using System.Text.Json;
using MusicRecognition.Infrastructure.Configuration.Layout;
using Xunit;

namespace MusicRecognition.Infrastructure.Tests.Configuration.Layout;

// Reads the same contract file as tests/layout/verify-layout.ps1.
// A rule change that only updates one side makes this test fail.
public sealed class LayoutContractTests
{
    private static readonly string CasesPath = FindCasesPath();

    [Fact]
    public void Shared_cases_match_installation_layout()
    {
        if (!OperatingSystem.IsWindows())
        {
            // The checked-in cases describe the shipped Windows layout.
            return;
        }

        using var document = JsonDocument.Parse(File.ReadAllText(CasesPath));
        foreach (var item in document.RootElement.GetProperty("installation").EnumerateArray())
        {
            var name = item.GetProperty("name").GetString();
            var layout = LayoutResolver.ResolveInstallation(
                item.GetProperty("installRoot").GetString()!,
                item.GetProperty("version").GetString()!);
            var expected = item.GetProperty("expected");

            AssertPath(expected.GetProperty("installRoot").GetString(), layout.InstallRoot, name);
            AssertPath(expected.GetProperty("appRoot").GetString(), layout.AppRoot, name);
            AssertPath(expected.GetProperty("versionRoot").GetString(), layout.VersionRoot, name);
            AssertPath(expected.GetProperty("currentPointer").GetString(), layout.CurrentPointer, name);
            AssertPath(expected.GetProperty("statePath").GetString(), layout.StatePath, name);
            AssertPath(expected.GetProperty("dataRoot").GetString(), layout.DataRoot, name);
            AssertPath(expected.GetProperty("binRoot").GetString(), layout.BinRoot, name);
            AssertPath(expected.GetProperty("launcherPath").GetString(), layout.LauncherPath, name);
        }
    }

    [Fact]
    public void Shared_cases_match_repository_layout()
    {
        if (!OperatingSystem.IsWindows())
        {
            // The checked-in cases describe the shipped Windows layout.
            return;
        }

        using var document = JsonDocument.Parse(File.ReadAllText(CasesPath));
        foreach (var item in document.RootElement.GetProperty("repository").EnumerateArray())
        {
            var name = item.GetProperty("name").GetString();
            var layout = LayoutResolver.ResolveRepository(item.GetProperty("repositoryRoot").GetString()!);
            var expected = item.GetProperty("expected");

            AssertPath(expected.GetProperty("root").GetString(), layout.Root, name);
            AssertPath(expected.GetProperty("scriptsRoot").GetString(), layout.ScriptsRoot, name);
            AssertPath(expected.GetProperty("runtimeScriptsRoot").GetString(), layout.RuntimeScriptsRoot, name);
            AssertPath(expected.GetProperty("toolsRoot").GetString(), layout.ToolsRoot, name);
            AssertPath(expected.GetProperty("setupScriptPath").GetString(), layout.SetupScriptPath, name);
            AssertPath(expected.GetProperty("layoutLibraryPath").GetString(), Path.Combine(layout.ScriptsRoot, "lib", "layout.ps1"), name);
        }
    }

    [Fact]
    public void Shared_cases_match_runtime_layout()
    {
        if (!OperatingSystem.IsWindows())
        {
            // The checked-in cases describe the shipped Windows layout.
            return;
        }

        using var document = JsonDocument.Parse(File.ReadAllText(CasesPath));
        foreach (var item in document.RootElement.GetProperty("runtime").EnumerateArray())
        {
            var name = item.GetProperty("name").GetString();
            var layout = LayoutResolver.ResolveRuntime(item.GetProperty("runtimeRoot").GetString()!);
            var expected = item.GetProperty("expected");

            AssertPath(expected.GetProperty("runtimeRoot").GetString(), layout.RuntimeRoot, name);
            AssertPath(expected.GetProperty("manifestPath").GetString(), layout.ManifestPath, name);
            AssertPath(expected.GetProperty("engineRoot").GetString(), layout.EngineRoot, name);
            AssertPath(expected.GetProperty("adapterClasses").GetString(), layout.AdapterClasses, name);
            AssertPath(expected.GetProperty("python").GetString(), layout.Python, name);
            AssertPath(expected.GetProperty("pdftoppm").GetString(), layout.Pdftoppm, name);
            AssertPath(expected.GetProperty("font").GetString(), layout.Font, name);
        }
    }

    [Fact]
    public void Shared_cases_reject_invalid_inputs()
    {
        using var document = JsonDocument.Parse(File.ReadAllText(CasesPath));
        foreach (var item in document.RootElement.GetProperty("invalid").EnumerateArray())
        {
            var name = item.GetProperty("name").GetString();
            var operation = item.GetProperty("operation").GetString();
            Exception? exception = null;
            try
            {
                switch (operation)
                {
                    case "installation":
                        LayoutResolver.ResolveInstallation(
                            item.GetProperty("installRoot").GetString()!,
                            item.GetProperty("version").GetString()!);
                        break;
                    case "repository":
                        LayoutResolver.ResolveRepository(item.GetProperty("repositoryRoot").GetString()!);
                        break;
                    case "runtime":
                        LayoutResolver.ResolveRuntime(item.GetProperty("runtimeRoot").GetString()!);
                        break;
                    default:
                        throw new InvalidOperationException("Unknown operation " + operation);
                }
            }
            catch (Exception caught)
            {
                exception = caught;
            }

            Assert.True(exception is ArgumentException, $"Case '{name}' should be rejected with ArgumentException, got {exception?.GetType().Name ?? "success"}.");
        }
    }

    private static string FindCasesPath()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null)
        {
            var candidate = Path.Combine(directory.FullName, "tests", "layout", "layout-cases.json");
            if (File.Exists(candidate)) return candidate;
            directory = directory.Parent;
        }

        throw new FileNotFoundException("tests/layout/layout-cases.json was not found above " + AppContext.BaseDirectory);
    }

    private static void AssertPath(string? expected, string actual, string? caseName)
    {
        Assert.NotNull(expected);
        var expectedPath = Path.TrimEndingDirectorySeparator(Path.GetFullPath(expected));
        var actualPath = Path.TrimEndingDirectorySeparator(Path.GetFullPath(actual));
        if (OperatingSystem.IsWindows())
        {
            Assert.Equal(expectedPath, actualPath, ignoreCase: true);
            return;
        }

        Assert.Equal(expectedPath, actualPath);
    }
}
