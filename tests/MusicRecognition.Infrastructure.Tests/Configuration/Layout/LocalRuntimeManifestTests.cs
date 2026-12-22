using System.Text.Json;
using MusicRecognition.Infrastructure.Configuration.Layout;
using Xunit;

namespace MusicRecognition.Infrastructure.Tests.Configuration.Layout;

public sealed class LocalRuntimeManifestTests
{
    private static string TempPath(string name) =>
        Path.Combine(Path.GetTempPath(), "mr-runtime-" + name + "-" + Guid.NewGuid().ToString("N"));

    [Fact]
    public void Read_returns_paths_and_validates_runtime_files()
    {
        var root = TempPath("valid");
        try
        {
            var expected = CreateRuntime(root);

            var manifest = LocalRuntimeManifest.Read(root);

            Assert.Equal(root, manifest.RuntimeRoot);
            Assert.Equal("5.11.0", manifest.EngineVersion);
            Assert.Equal(expected.EngineRoot, manifest.EngineRoot);
            Assert.Equal(expected.AdapterClasses, manifest.AdapterClasses);
            Assert.Equal(expected.Python, manifest.Python);
            Assert.Equal(expected.Pdftoppm, manifest.Pdftoppm);
            Assert.Equal(expected.Font, manifest.Font);
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root, true); }
    }

    [Fact]
    public void Read_rejects_a_missing_manifest()
    {
        var root = TempPath("missing");
        try
        {
            var error = Assert.Throws<InvalidOperationException>(() => LocalRuntimeManifest.Read(root));
            Assert.Contains("runtime manifest was not found", error.Message);
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root, true); }
    }

    [Fact]
    public void Read_rejects_an_unready_manifest()
    {
        var root = TempPath("unready");
        try
        {
            CreateRuntime(root, status: "incomplete");
            var error = Assert.Throws<InvalidOperationException>(() => LocalRuntimeManifest.Read(root));
            Assert.Contains("is not ready", error.Message);
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root, true); }
    }

    [Fact]
    public void Read_rejects_missing_adapter_class()
    {
        var root = TempPath("adapter");
        try
        {
            var runtime = CreateRuntime(root);
            File.Delete(Path.Combine(runtime.AdapterClasses, "musicrecognition", "poc", "ExportNotes.class"));
            var error = Assert.Throws<InvalidOperationException>(() => LocalRuntimeManifest.Read(root));
            Assert.Contains("ExportNotes.class", error.Message);
        }
        finally { if (Directory.Exists(root)) Directory.Delete(root, true); }
    }

    private static RuntimeFiles CreateRuntime(string root, string status = "ready")
    {
        var engineRoot = Path.Combine(root, "engines", "audiveris", "5.11.0");
        var adapterClasses = Path.Combine(root, "adapter", "classes");
        var python = Path.Combine(root, "python", "Scripts", OperatingSystem.IsWindows() ? "python.exe" : "python3");
        var poppler = Path.Combine(root, "poppler", "bin", OperatingSystem.IsWindows() ? "pdftoppm.exe" : "pdftoppm");
        var font = Path.Combine(root, "fonts", "seguisym.ttf");
        var java = Path.Combine(engineRoot, "runtime", "bin", OperatingSystem.IsWindows() ? "java.exe" : "java");
        Directory.CreateDirectory(engineRoot);
        Directory.CreateDirectory(Path.Combine(adapterClasses, "musicrecognition", "poc"));
        Directory.CreateDirectory(Path.GetDirectoryName(python)!);
        Directory.CreateDirectory(Path.GetDirectoryName(poppler)!);
        Directory.CreateDirectory(Path.GetDirectoryName(font)!);
        Directory.CreateDirectory(Path.GetDirectoryName(java)!);
        File.WriteAllText(java, "");
        File.WriteAllText(Path.Combine(adapterClasses, "musicrecognition", "poc", "ExportNotes.class"), "");
        File.WriteAllText(python, "");
        File.WriteAllText(poppler, "");
        File.WriteAllText(font, "");
        File.WriteAllText(Path.Combine(root, "runtime.json"), JsonSerializer.Serialize(new
        {
            status,
            engine = new { version = "5.11.0", root = engineRoot, java },
            adapter = new { classes = adapterClasses },
            python = new { executable = python },
            poppler = new { executable = poppler },
            font = new { path = font },
        }));
        return new RuntimeFiles(engineRoot, adapterClasses, python, poppler, font);
    }

    private sealed record RuntimeFiles(string EngineRoot, string AdapterClasses, string Python, string Pdftoppm, string Font);
}
