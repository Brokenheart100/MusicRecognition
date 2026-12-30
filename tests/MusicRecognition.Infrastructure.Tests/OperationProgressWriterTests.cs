using System.Text.Json;
using MusicRecognition.Application;
using MusicRecognition.Infrastructure.Recognition;
using Xunit;

public sealed class OperationProgressWriterTests : IDisposable
{
    private readonly string root = Directory.CreateTempSubdirectory("mr-progress-writer-").FullName;

    public void Dispose()
    {
        try { Directory.Delete(root, true); }
        catch (IOException) { }
    }

    [Theory]
    [InlineData("@@musicrecognition/progress {\"percent\":42,\"stage\":\"clef-scan\"}", 42, "clef-scan")]
    [InlineData("@@musicrecognition/progress {\"percent\":0}", 0, "")]
    public void Marker_lines_are_parsed_into_percent_and_stage(string line, int percent, string stage)
    {
        Assert.True(OperationProgressWriter.TryParse(line, out var actualPercent, out var actualStage));
        Assert.Equal(percent, actualPercent);
        Assert.Equal(stage, actualStage);
    }

    [Theory]
    [InlineData("INFO Main | normal log line")]
    [InlineData("@@musicrecognition/progress {not-json")]
    [InlineData("@@musicrecognition/progress {\"percent\":101}")]
    [InlineData("@@musicrecognition/progress {\"percent\":-1}")]
    [InlineData("@@musicrecognition/progress {\"percent\":\"42\"}")]
    public void Ordinary_or_invalid_lines_are_not_progress_markers(string line)
    {
        Assert.False(OperationProgressWriter.TryParse(line, out _, out _));
    }

    [Fact]
    public async Task Progress_is_monotonic_clamped_and_written_for_the_right_operation()
    {
        var recognize = OperationProgressWriter.TryCreate("recognize", [], root)!;
        await recognize.ResetAsync();
        Assert.Equal(0, await ReadPercent(JobProgressFiles.Recognition));
        await recognize.ReportAsync(42, "clef-scan");
        await recognize.ReportAsync(30, "older");
        await recognize.ReportAsync(150, "too-high");
        var payload = await ReadPayload(JobProgressFiles.Recognition);
        Assert.Equal(99, payload.GetProperty("percent").GetInt32());
        Assert.Equal("too-high", payload.GetProperty("stage").GetString());

        var render = OperationProgressWriter.TryCreate("render", ["--version", "3"], root)!;
        await render.ResetAsync();
        await render.ReportAsync(57, "layout");
        Assert.Equal(57, await ReadPercent(JobProgressFiles.Layout(3)));
        await render.CompleteAsync();
        Assert.Equal(99, await ReadPercent(JobProgressFiles.Layout(3)));
    }

    [Fact]
    public async Task Reset_clears_stale_progress_from_an_earlier_attempt()
    {
        var first = OperationProgressWriter.TryCreate("recognize", [], root)!;
        await first.ReportAsync(88, "first");
        var second = OperationProgressWriter.TryCreate("recognize", [], root)!;
        await second.ResetAsync();
        Assert.Equal(0, await ReadPercent(JobProgressFiles.Recognition));
    }

    [Fact]
    public void Only_recognize_and_render_runs_create_progress_writers()
    {
        Assert.NotNull(OperationProgressWriter.TryCreate("recognize", [], root));
        Assert.NotNull(OperationProgressWriter.TryCreate("render", ["--version", "2"], root));
        Assert.Null(OperationProgressWriter.TryCreate("render", [], root));
        Assert.Null(OperationProgressWriter.TryCreate("render", ["--version", "0"], root));
        Assert.Null(OperationProgressWriter.TryCreate("prepare", [], root));
    }

    private async Task<int> ReadPercent(string fileName)
    {
        var payload = await ReadPayload(fileName);
        return payload.GetProperty("percent").GetInt32();
    }

    private async Task<JsonElement> ReadPayload(string fileName)
    {
        using var document = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(root, fileName)));
        return document.RootElement.Clone();
    }
}
