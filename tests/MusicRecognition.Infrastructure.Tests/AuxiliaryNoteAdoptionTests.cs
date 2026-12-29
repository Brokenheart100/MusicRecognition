using System.Text.Json;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Recognition;
using Xunit;

public sealed class AuxiliaryNoteAdoptionTests
{
    private static ScoreSnapshot Snapshot(params Note[] notes) =>
        new(2000, 3000, 20, "Audiveris 5.11.0", NumberingOptions.FixedC, notes, [], AnnotationStyle.Default);

    private static Note EngineNote(int interId = 7) =>
        new(Guid.NewGuid(), interId, 1, 1, 1, 1, new Pitch(Step.C, 0, 4), new Rect(20, 30, 20, 20), new NumberedLabel(1, 0, 0), System: 1);

    [Fact]
    public void Auto_adopted_candidates_become_manual_notes_with_layout_geometry()
    {
        var engine = EngineNote();
        const string artifact = """
        {
          "status": "ok",
          "candidates": [
            { "id": "aux-1", "x": 806.7, "y": 2665.9, "w": 22.2, "h": 19.2,
              "staff": 8, "staffInPart": 1, "system": 4, "measure": 13, "part": 1, "voice": 5,
              "pitch": { "step": "D", "alter": 1, "octave": 4 },
              "confidence": 0.994, "staffPositionConfidence": 0.9991, "autoAdopted": true },
            { "id": "aux-2", "x": 900.0, "y": 2665.9, "w": 22.0, "h": 19.0,
              "staff": 8, "staffInPart": 1, "system": 4, "measure": 13, "part": 1, "voice": 5,
              "pitch": { "step": "E", "alter": 0, "octave": 4 },
              "confidence": 0.72, "staffPositionConfidence": 0.99, "autoAdopted": false },
            { "id": "aux-3", "x": 1811.0, "y": 2700.0, "w": 20.0, "h": 18.0,
              "staff": 8, "staffInPart": 1, "system": 4, "measure": 14, "part": 1, "voice": 5,
              "pitch": { "step": "F", "alter": 2, "octave": 3 },
              "confidence": 0.998, "staffPositionConfidence": 0.999, "autoAdopted": true }
          ]
        }
        """;
        using var document = JsonDocument.Parse(artifact);

        var updated = AuxiliaryNoteAdoption.Apply(Snapshot(engine), document.RootElement);

        Assert.Equal(3, updated.Notes.Length);
        Assert.Same(engine, updated.Notes[0]);
        var first = updated.Notes[1];
        Assert.Equal(-1, first.InterId);
        Assert.True(first.Manual);
        Assert.False(first.RegionRecognized);
        Assert.Null(first.ChordId);
        Assert.Null(first.Placement);
        Assert.Equal((13, 1, 8, 5, 4, 1), (first.Measure, first.Part, first.Staff, first.Voice, first.System, first.StaffInPart));
        Assert.Equal(new Pitch(Step.D, 1, 4), first.Pitch);
        Assert.Equal(new Rect(795.6, 2656.3, 22.2, 19.2), first.Bounds);
        Assert.Equal(new NumberedLabel(2, 1, 0), first.Label);
        Assert.NotEqual(Guid.Empty, first.Id);
        var second = updated.Notes[2];
        Assert.Equal(-2, second.InterId);
        Assert.Equal(new Pitch(Step.F, 2, 3), second.Pitch);
        Assert.Equal(new Rect(1801.0, 2691.0, 20.0, 18.0), second.Bounds);
        Assert.Equal(new NumberedLabel(4, 2, -1), second.Label);
        Assert.True(second.Manual);
    }

    [Fact]
    public void Ignores_failed_artifacts_review_candidates_and_malformed_auto_entries()
    {
        var engine = EngineNote();
        var failed = JsonDocument.Parse("""{"status":"failed","candidates":[{"autoAdopted":true}]}""").RootElement;
        Assert.Single(AuxiliaryNoteAdoption.Apply(Snapshot(engine), failed).Notes);

        const string artifact = """
        {
          "status": "ok",
          "candidates": [
            { "autoAdopted": true, "x": 100, "y": 100, "w": 20, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1, "pitch": { "step": "C", "alter": 3, "octave": 4 } },
            { "autoAdopted": true, "x": 100, "y": 100, "w": 20, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1, "pitch": { "step": "X", "alter": 0, "octave": 4 } },
            { "autoAdopted": true, "x": 100, "y": 100, "w": 20, "h": 20, "staff": 1, "measure": 0, "part": 1, "voice": 1, "pitch": { "step": "C", "alter": 0, "octave": 4 } },
            { "autoAdopted": true, "x": 100, "y": 100, "w": 5000, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1, "pitch": { "step": "C", "alter": 0, "octave": 4 } },
            { "autoAdopted": true, "x": 100, "y": 100, "w": 20, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1 },
            { "autoAdopted": true, "x": 100, "y": 100, "w": 20, "h": 20, "staff": 2, "measure": 2, "part": 1, "voice": 1, "pitch": { "step": "A", "alter": -2, "octave": 9 } }
          ]
        }
        """;
        using var document = JsonDocument.Parse(artifact);

        var updated = AuxiliaryNoteAdoption.Apply(Snapshot(engine), document.RootElement);

        Assert.Equal(2, updated.Notes.Length);
        var adopted = updated.Notes[1];
        Assert.Equal(-1, adopted.InterId);
        Assert.Equal(new Pitch(Step.A, -2, 9), adopted.Pitch);
        Assert.Equal(2, adopted.Measure);
        Assert.Equal(2, adopted.Staff);
        Assert.Null(adopted.System);
        Assert.True(adopted.Manual);
    }

    [Fact]
    public void Continues_negative_inter_ids_below_existing_manual_notes_and_keeps_snapshot_immutable()
    {
        var engine = EngineNote(7);
        var existingManual = new Note(Guid.NewGuid(), -3, 2, 1, 2, 1, new Pitch(Step.E, 0, 4), new Rect(300, 300, 20, 20),
            Numbering.Convert(new Pitch(Step.E, 0, 4), 2, NumberingOptions.FixedC), System: 1, Manual: true);
        var snapshot = Snapshot(engine, existingManual);
        using var document = JsonDocument.Parse("""
        { "status": "ok", "candidates": [
          { "autoAdopted": true, "x": 100.004, "y": 100.004, "w": 20, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1, "pitch": { "step": "C", "alter": 0, "octave": 4 } },
          { "autoAdopted": true, "x": 200, "y": 200, "w": 20, "h": 20, "staff": 1, "measure": 1, "part": 1, "voice": 1, "pitch": { "step": "D", "alter": 0, "octave": 4 } }
        ] }
        """);

        var updated = AuxiliaryNoteAdoption.Apply(snapshot, document.RootElement);

        Assert.Equal(new[] { 7, -3, -4, -5 }, updated.Notes.Select(note => note.InterId));
        Assert.Equal(new Rect(90.0, 90.0, 20, 20), updated.Notes[2].Bounds);
        Assert.Equal(2, snapshot.Notes.Length);
        Assert.True(updated.Notes[3].Manual);
    }
}
