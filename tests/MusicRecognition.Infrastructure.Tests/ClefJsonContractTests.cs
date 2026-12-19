using System.Text.Json;
using MusicRecognition.Application.Commands;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.ValueObjects;
using Xunit;

public sealed class ClefJsonContractTests
{
    [Fact]
    public void Old_snapshots_without_clef_fields_still_deserialize()
    {
        var oldJson = """{"width":1000,"height":1000,"interline":10,"engine":"Audiveris","numbering":{"mode":"FixedC","keys":[]},"notes":[],"warnings":[]}""";
        var snapshot = ScoreJson.Read<ScoreSnapshot>(oldJson);
        Assert.Null(snapshot.ClefTimeline);
        Assert.Null(snapshot.ClefReview);
        Assert.Null(snapshot.ClefChange);
    }

    [Fact]
    public void Score_snapshot_and_revision_request_use_expected_clef_json_fields()
    {
        var timeline = Timeline();
        var review = new ClefReview(1, "needs_review",
            [new ClefIssue("missing_start_clef", 1, 2, 1, 10, "unknown", "timeline", 2, "detail")],
            [new ClefCandidate(1, 1, 2, "bass", 0.4, 10, 20, 30, 40, false, 0.4, 1)],
            new ClefResolution(2, 1, 1), 3);
        var change = new ClefChange(timeline, timeline, "alice", new DateTimeOffset(2026, 12, 19, 0, 0, 0, TimeSpan.Zero));
        var snapshot = new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC, [], [], AnnotationStyle.Default, timeline, review, change);

        using var document = JsonDocument.Parse(ScoreJson.Write(snapshot));
        var root = document.RootElement;
        Assert.True(root.TryGetProperty("clefTimeline", out var timelineElement));
        Assert.True(root.TryGetProperty("clefReview", out var reviewElement));
        Assert.True(root.TryGetProperty("clefChange", out var changeElement));
        AssertObjectKeys(timelineElement, "schemaVersion", "ruleVersion", "interline", "staves");
        var staffElement = timelineElement.GetProperty("staves")[0];
        AssertObjectKeys(staffElement, "system", "staff", "staffInPart", "events", "centerY");
        var eventElement = staffElement.GetProperty("events")[0];
        AssertObjectKeys(eventElement, "id", "x", "kind", "size", "courtesy", "active", "source", "confidence", "bbox", "measure");
        AssertObjectKeys(reviewElement, "schemaVersion", "status", "reasons", "pendingCandidates", "resolution", "diagnosticCount");
        AssertObjectKeys(reviewElement.GetProperty("reasons")[0], "code", "staff", "staffInPart", "measure", "x", "kind", "source", "skipped", "detail");
        AssertObjectKeys(reviewElement.GetProperty("pendingCandidates")[0], "measure", "staff", "staffInPart", "kind", "score", "x", "y", "w", "h", "confirmed", "confidence", "skipped");
        AssertObjectKeys(reviewElement.GetProperty("resolution"), "resolved", "changed", "unresolved");
        AssertObjectKeys(changeElement, "before", "after", "operator", "recordedAt");
        Assert.Equal("alice", changeElement.GetProperty("operator").GetString());
        Assert.Equal("2026-12-19T00:00:00+00:00", changeElement.GetProperty("recordedAt").GetString());

        var roundTrip = ScoreJson.Read<ScoreSnapshot>(ScoreJson.Write(snapshot));
        Assert.NotNull(roundTrip.ClefTimeline);
        Assert.Equal("e1", roundTrip.ClefTimeline!.Staves[0].Events[0].Id);
        Assert.NotNull(roundTrip.ClefReview);
        Assert.Equal("missing_start_clef", roundTrip.ClefReview!.Reasons[0].Code);
        Assert.Equal("alice", roundTrip.ClefChange!.Operator);

        var request = new RevisionRequest(1, [], NumberingOptions.FixedC, ClefTimeline: timeline, Operator: "alice");
        using var requestDocument = JsonDocument.Parse(ScoreJson.Write(request));
        Assert.True(requestDocument.RootElement.TryGetProperty("clefTimeline", out _));
        Assert.Equal("alice", requestDocument.RootElement.GetProperty("operator").GetString());
        var requestRoundTrip = ScoreJson.Read<RevisionRequest>(ScoreJson.Write(request));
        Assert.NotNull(requestRoundTrip.ClefTimeline);
        Assert.Equal("alice", requestRoundTrip.Operator);
    }

    [Fact]
    public void Openapi_snapshot_exposes_clef_contract_schemas()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "MusicRecognition.slnx"))) directory = directory.Parent;
        Assert.NotNull(directory);
        var specPath = Path.Combine(directory!.FullName, "MusicRecognition.Web", "openapi", "score-api.json");
        using var document = JsonDocument.Parse(File.ReadAllText(specPath));
        var schemas = document.RootElement.GetProperty("components").GetProperty("schemas");
        foreach (var name in new[] { "ClefTimeline", "ClefStaffTimeline", "ClefEvent", "ClefReview", "ClefIssue", "ClefCandidate", "ClefResolution", "ClefChange" })
        {
            Assert.True(schemas.TryGetProperty(name, out var schema), $"Missing OpenAPI schema {name}.");
            var properties = schema.GetProperty("properties").EnumerateObject().Select(p => p.Name).OrderBy(n => n, StringComparer.Ordinal).ToArray();
            var required = schema.GetProperty("required").EnumerateArray().Select(v => v.GetString()!).OrderBy(n => n, StringComparer.Ordinal).ToArray();
            Assert.Equal(properties, required);
        }
        AssertClefFields(schemas.GetProperty("ScoreSnapshot"), "clefTimeline", "clefReview", "clefChange");
        AssertClefFields(schemas.GetProperty("RevisionRequest"), "clefTimeline", "operator");
    }

    private static void AssertClefFields(JsonElement schema, params string[] fields)
    {
        var properties = schema.GetProperty("properties");
        var required = schema.GetProperty("required").EnumerateArray().Select(v => v.GetString()!).ToHashSet();
        foreach (var field in fields)
        {
            Assert.True(properties.TryGetProperty(field, out _), $"Missing property {field}.");
            Assert.Contains(field, required);
        }
    }

    private static void AssertObjectKeys(JsonElement element, params string[] expected)
    {
        var actual = element.EnumerateObject().Select(p => p.Name).OrderBy(n => n, StringComparer.Ordinal).ToArray();
        Assert.Equal(expected.OrderBy(n => n, StringComparer.Ordinal).ToArray(), actual);
    }

    private static ClefTimeline Timeline() =>
        new(1, 1, 10,
        [
            new ClefStaffTimeline(1, 2, 1,
            [new ClefEvent("e1", 10, "treble", "normal", false, true, "engine", 0.9, [10, 0, 10, 20], 1)], 100),
        ]);
}
