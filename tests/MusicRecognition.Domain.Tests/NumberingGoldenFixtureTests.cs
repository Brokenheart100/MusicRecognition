using System.Text.Json;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;
using Xunit;

// 前端 previewNumberedLabel 是 Domain Numbering.Convert 的镜像；两边共同读取 tests/fixtures/numbering-golden.json。
// 任何一端改动换算规则，另一端的测试会立即因同一黄金用例失败，避免草稿预览和服务端保存的简谱不一致。
public sealed class NumberingGoldenFixtureTests
{
    [Fact]
    public void Domain_numbering_matches_shared_golden_cases()
    {
        using var document = JsonDocument.Parse(File.ReadAllText(FindFixture()));
        var cases = document.RootElement.GetProperty("cases");
        Assert.True(cases.GetArrayLength() >= 12, "Golden fixture is unexpectedly small.");
        var failures = new List<string>();
        foreach (var item in cases.EnumerateArray())
        {
            var name = item.GetProperty("name").GetString() ?? "unnamed";
            var pitchElement = item.GetProperty("pitch");
            var pitch = new Pitch(ParseStep(pitchElement.GetProperty("step").GetString()), pitchElement.GetProperty("alter").GetInt32(), pitchElement.GetProperty("octave").GetInt32());
            var numbering = item.GetProperty("numbering");
            var mode = Enum.Parse<NumberingMode>(numbering.GetProperty("mode").GetString() ?? string.Empty, ignoreCase: true);
            var keys = numbering.GetProperty("keys").EnumerateArray().Select(ParseKey).ToArray();
            var expectedElement = item.GetProperty("expected");
            var expected = new NumberedLabel(expectedElement.GetProperty("degree").GetInt32(), expectedElement.GetProperty("alteration").GetInt32(), expectedElement.GetProperty("octaveDots").GetInt32());
            var actual = Numbering.Convert(pitch, item.GetProperty("measure").GetInt32(), new NumberingOptions(mode, keys));
            if (actual != expected) failures.Add($"{name}: expected {expected}, got {actual}");
        }
        Assert.Empty(failures);
    }

    private static KeyChange ParseKey(JsonElement item)
    {
        var tonicElement = item.GetProperty("tonic");
        var tonic = new Pitch(ParseStep(tonicElement.GetProperty("step").GetString()), tonicElement.GetProperty("alter").GetInt32(), tonicElement.GetProperty("octave").GetInt32());
        return new KeyChange(item.GetProperty("startMeasure").GetInt32(), tonic, Enum.Parse<ScaleKind>(item.GetProperty("scale").GetString() ?? string.Empty, ignoreCase: true));
    }

    private static Step ParseStep(string? value) => Enum.Parse<Step>(value ?? string.Empty, ignoreCase: true);

    private static string FindFixture()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null)
        {
            var candidate = Path.Combine(directory.FullName, "tests", "fixtures", "numbering-golden.json");
            if (File.Exists(candidate)) return candidate;
            directory = directory.Parent;
        }
        throw new FileNotFoundException("tests/fixtures/numbering-golden.json was not found above " + AppContext.BaseDirectory);
    }
}
