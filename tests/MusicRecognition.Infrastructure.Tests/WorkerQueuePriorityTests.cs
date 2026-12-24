using MusicRecognition.Infrastructure;
using MusicRecognition.Infrastructure.BackgroundJobs;
using MusicRecognition.Infrastructure.Configuration;
using TickerQ.Utilities;
using TickerQ.Utilities.Enums;
using Xunit;

public sealed class WorkerQueuePriorityTests
{
    [Theory]
    [InlineData(1, 2)]
    [InlineData(2, 3)]
    [InlineData(4, 5)]
    public void TickerQ_scheduler_reserves_one_layout_slot_on_top_of_recognition_workers(int recognitionWorkers, int expectedTotal)
    {
        var scheduler = new SchedulerOptionsBuilder();
        DependencyInjection.ConfigureTickerQScheduler(scheduler, new RecognitionOptions { WorkerCount = recognitionWorkers });

        // 1 个识谱槽（默认）加 1 个专用排版槽；调高 WorkerCount 只增加识谱并发，不会占掉排版槽。
        Assert.Equal(expectedTotal, scheduler.MaxConcurrency);
        Assert.Equal(TimeSpan.FromSeconds(1), scheduler.MinPollingInterval);
    }

    [Fact]
    public void TickerQ_registry_caps_layout_at_one_and_applies_configured_recognition_concurrency()
    {
        // 生成器在模块初始化时登记函数；运行时的 Configure 在 Build 前覆盖识谱并发上限。
        TickerFunctionProvider.Configure(ScoreTickerJobs.RecognizeFunction, maxConcurrency: 2);
        TickerFunctionProvider.Build();

        Assert.True(TickerFunctionProvider.TickerFunctions.TryGetValue(ScoreTickerJobs.RecognizeFunction, out var recognize));
        Assert.Equal(2, recognize.MaxConcurrency);
        Assert.True(TickerFunctionProvider.TickerFunctions.TryGetValue(ScoreTickerJobs.LayoutFunction, out var layout));
        Assert.Equal(1, layout.MaxConcurrency);
        Assert.Equal(TickerTaskPriority.High, layout.Priority);
    }
}
