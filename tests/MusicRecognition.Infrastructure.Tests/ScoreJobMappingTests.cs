using MusicRecognition.Application;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Mappings;
using Xunit;

public sealed class ScoreJobMappingTests
{
    [Fact]
    public void Job_view_maps_all_public_fields_and_leaves_pages_for_aggregation()
    {
        var created = new DateTimeOffset(2026, 12, 24, 8, 0, 0, TimeSpan.FromHours(8));
        var updated = created.AddMinutes(5);
        var job = new ScoreJob
        {
            Id = Guid.NewGuid(), FileName = "score.pdf", State = "Processing", Attempts = 2, CurrentRevision = 3,
            CancelRequested = true, ErrorCode = "engine-error", ErrorMessage = "failed", CreatedAt = created, UpdatedAt = updated,
            Preprocessing = PreprocessingMode.Adaptive, PageCount = 4, Engine = RecognitionEngineKind.Copisteria, MusicFamily = MusicFontFamily.Leland,
            TokenHash = "token-hash", RequestHash = "request-hash", FileHash = "file-hash", Extension = ".pdf",
            ParentId = Guid.NewGuid(), PageNumber = 2, PagesPrepared = true, BackgroundId = "background-1",
            RegionX = 1, RegionY = 2, RegionWidth = 3, RegionHeight = 4, RegionBaseRevision = 2, Version = 9
        };

        var view = ScoreJobMappings.ToJobView(job);

        Assert.Equal(job.Id, view.Id);
        Assert.Equal("score.pdf", view.FileName);
        Assert.Equal("Processing", view.State);
        Assert.Equal(2, view.Attempts);
        Assert.Equal(3, view.CurrentRevision);
        Assert.True(view.CancelRequested);
        Assert.Equal("engine-error", view.ErrorCode);
        Assert.Equal("failed", view.ErrorMessage);
        Assert.Equal(created, view.CreatedAt);
        Assert.Equal(updated, view.UpdatedAt);
        Assert.Equal(PreprocessingMode.Adaptive, view.Preprocessing);
        Assert.Equal(4, view.PageCount);
        Assert.Equal(RecognitionEngineKind.Copisteria, view.Engine);
        Assert.Equal(MusicFontFamily.Leland, view.MusicFamily);
        Assert.Null(view.Pages);
    }

    [Fact]
    public void Agent_summary_maps_lowercase_fields_and_keeps_engine_name()
    {
        var created = new DateTimeOffset(2026, 12, 24, 8, 0, 0, TimeSpan.FromHours(8));
        var job = new ScoreJob
        {
            Id = Guid.NewGuid(), FileName = "score.pdf", Extension = ".pdf", State = "Queued",
            Preprocessing = PreprocessingMode.Adaptive, Engine = RecognitionEngineKind.Copisteria, MusicFamily = MusicFontFamily.Leland,
            CreatedAt = created, UpdatedAt = created.AddMinutes(1), Attempts = 2, CurrentRevision = 3, PageCount = 4,
            TokenHash = "token-hash", RequestHash = "request-hash", FileHash = "file-hash", BackgroundId = "background-1"
        };

        var summary = ScoreJobMappings.ToAgentTaskSummary(job, 12345);

        Assert.Equal(job.Id, summary.TaskId);
        Assert.Equal("score.pdf", summary.FileName);
        Assert.Equal(".pdf", summary.Extension);
        Assert.Equal("Queued", summary.State);
        Assert.Equal("adaptive", summary.Preprocessing);
        Assert.Equal("Copisteria", summary.Engine);
        Assert.Equal("leland", summary.MusicFamily);
        Assert.Equal(12345, summary.SizeBytes);
        Assert.Equal(created, summary.CreatedAt);
    }
}
