using System.Text.Json;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Recognition;
using Xunit;

public sealed class RecognitionSnapshotJsonTests
{
    [Fact]
    public void Parses_notes_warnings_timeline_review_and_skips_label_skipped_notes()
    {
        const string json = """
        {
          "width": 1000, "height": 1200, "interline": 10, "engine": "Audiveris",
          "warnings": ["w1"],
          "notes": [
            { "interId": 5, "measure": 2, "part": 1, "staff": 1, "voice": 1, "step": "C", "alter": 0, "octave": 4,
              "bounds": [10, 20, 30, 40], "system": 1, "chordId": 7, "staffInPart": 2 },
            { "interId": 6, "measure": 2, "part": 1, "staff": 1, "voice": 1, "step": "D", "alter": 0, "octave": 4,
              "bounds": [50, 60, 70, 80], "skipLabel": true }
          ],
          "clefTimeline": {
            "schemaVersion": 2, "ruleVersion": 3, "interline": 10,
            "staves": [
              { "system": 1, "staff": 1, "staffInPart": 2, "centerY": 100,
                "events": [
                  { "x": 10, "kind": "treble", "size": "small", "courtesy": false, "active": true, "source": "engine", "confidence": 0.9, "bbox": [1, 2, 3, 4], "measure": 1 }
                ] }
            ]
          },
          "clefReview": {
            "schemaVersion": 1, "status": "needs_review",
            "reasons": [ { "code": "missing_start_clef", "staff": 1, "staffInPart": 2, "measure": 1, "x": 10, "kind": "unknown", "source": "timeline", "skipped": 2, "detail": "detail" } ],
            "pendingCandidates": [ { "measure": 1, "staff": 1, "staffInPart": 2, "kind": "bass", "score": 0.4, "x": 10, "y": 20, "w": 30, "h": 40, "confirmed": false, "confidence": 0.4, "skipped": 1 } ],
            "resolution": { "resolved": 2, "changed": 1, "unresolved": 1 },
            "diagnosticCount": 3
          }
        }
        """;
        using var document = JsonDocument.Parse(json);
        var snapshot = RecognitionSnapshotJson.ParseSnapshot(document.RootElement);

        Assert.Equal(1000, snapshot.Width);
        Assert.Equal(1200, snapshot.Height);
        Assert.Equal(10, snapshot.Interline);
        Assert.Equal("Audiveris", snapshot.Engine);
        Assert.Equal(NumberingMode.FixedC, snapshot.Numbering.Mode);
        Assert.Empty(snapshot.Numbering.Keys);
        Assert.Equal(AnnotationStyle.Default, snapshot.AnnotationStyle);
        Assert.Equal(new[] { "w1" }, snapshot.Warnings);

        var note = Assert.Single(snapshot.Notes);
        Assert.Equal(5, note.InterId);
        Assert.Equal(2, note.Measure);
        Assert.Equal(new Pitch(Step.C, 0, 4), note.Pitch);
        Assert.Equal(new Rect(10, 20, 30, 40), note.Bounds);
        Assert.Equal(1, note.System);
        Assert.Equal(7, note.ChordId);
        Assert.Equal(2, note.StaffInPart);
        Assert.Equal(Numbering.Convert(new Pitch(Step.C, 0, 4), 2, NumberingOptions.FixedC), note.Label);
        Assert.False(note.Manual);

        var timeline = Assert.IsType<ClefTimeline>(snapshot.ClefTimeline);
        Assert.Equal(2, timeline.SchemaVersion);
        Assert.Equal(3, timeline.RuleVersion);
        var staff = Assert.Single(timeline.Staves);
        Assert.Equal(100d, staff.CenterY);
        var clefEvent = Assert.Single(staff.Events);
        Assert.Equal("s1-1-e0", clefEvent.Id);
        Assert.Equal(10d, clefEvent.X);
        Assert.Equal("treble", clefEvent.Kind);
        Assert.Equal("small", clefEvent.Size);
        Assert.Equal(new[] { 1d, 2d, 3d, 4d }, clefEvent.Bbox);
        Assert.Equal(1, clefEvent.Measure);

        var review = Assert.IsType<ClefReview>(snapshot.ClefReview);
        Assert.Equal("needs_review", review.Status);
        Assert.Equal(3, review.DiagnosticCount);
        var reason = Assert.Single(review.Reasons);
        Assert.Equal("missing_start_clef", reason.Code);
        Assert.Equal(2, reason.Skipped);
        Assert.Equal("detail", reason.Detail);
        var candidate = Assert.Single(review.PendingCandidates);
        Assert.Equal("bass", candidate.Kind);
        Assert.Equal(1, candidate.Skipped);
        Assert.Equal(new ClefResolution(2, 1, 1), review.Resolution);
    }

    [Fact]
    public void Restores_missing_event_ids_from_fallback_timeline_and_uses_fallback_when_timeline_absent()
    {
        const string json = """
        {
          "width": 1000, "height": 1200, "interline": 10, "engine": "Audiveris", "notes": [],
          "clefTimeline": {
            "staves": [
              { "system": 1, "staff": 2, "staffInPart": 1, "events": [
                { "x": 10, "kind": "treble", "size": "normal", "source": "engine", "confidence": 0.9 }
              ] }
            ]
          }
        }
        """;
        var fallbackEvent = new ClefEvent("e1", 10, "treble", "normal", false, true, "engine", 0.9, [10, 0, 10, 20], 1);
        var fallback = new ClefTimeline(1, 1, 10, [new ClefStaffTimeline(1, 2, 1, [fallbackEvent], 100)]);
        using var document = JsonDocument.Parse(json);
        var snapshot = RecognitionSnapshotJson.ParseSnapshot(document.RootElement, fallback);

        var restored = Assert.Single(Assert.Single(snapshot.ClefTimeline!.Staves).Events);
        Assert.Equal("e1", restored.Id);
        Assert.Null(restored.Measure);

        const string noTimeline = """{"width":1000,"height":1200,"interline":10,"engine":"Audiveris","notes":[]}""";
        using var noTimelineDocument = JsonDocument.Parse(noTimeline);
        var fallbackSnapshot = RecognitionSnapshotJson.ParseSnapshot(noTimelineDocument.RootElement, fallback);
        Assert.Same(fallback, fallbackSnapshot.ClefTimeline);
        Assert.Empty(fallbackSnapshot.Warnings);
        Assert.Null(fallbackSnapshot.ClefReview);
    }

    [Fact]
    public void Parses_double_sharp_target_pitch_within_domain_range()
    {
        // 第 10 页换谱号后 F 双升（alter=2）是合法音高；旧算法叠加调号得到 alter=3 才在领域构造处抛异常。
        const string json = """
        {
          "width": 2480, "height": 3509, "interline": 21, "engine": "Audiveris",
          "notes": [
            { "interId": 3131, "measure": 4, "part": 1, "staff": 3, "voice": 1, "step": "F", "alter": 2, "octave": 5,
              "bounds": [2062, 866, 27, 24], "system": 2, "chordId": 7511, "staffInPart": 0 }
          ]
        }
        """;
        using var document = JsonDocument.Parse(json);
        var snapshot = RecognitionSnapshotJson.ParseSnapshot(document.RootElement);

        var note = Assert.Single(snapshot.Notes);
        Assert.Equal(new Pitch(Step.F, 2, 5), note.Pitch);
        Assert.Equal(new NumberedLabel(4, 2, 1), note.Label);
    }
}
