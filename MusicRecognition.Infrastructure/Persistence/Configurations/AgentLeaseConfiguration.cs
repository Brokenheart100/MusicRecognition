using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;
using MusicRecognition.Application;

namespace MusicRecognition.Infrastructure.Persistence.Configurations;

internal sealed class AgentLeaseConfiguration : IEntityTypeConfiguration<AgentLease>
{
    public void Configure(EntityTypeBuilder<AgentLease> builder)
    {
        builder.ToTable("AgentLeases");
        builder.HasKey(l => l.TaskId);
        builder.Property(l => l.TokenHash).HasMaxLength(64).IsRequired();
        builder.Property(l => l.State).HasMaxLength(32).IsRequired();
        builder.Property(l => l.ErrorCode).HasMaxLength(64);
        builder.HasIndex(l => new { l.State, l.ExpiresAt });
        builder.HasIndex(l => l.DeviceId);
        builder.HasOne<ScoreJob>().WithMany().HasForeignKey(l => l.TaskId).OnDelete(DeleteBehavior.Cascade);
        builder.HasOne<AgentDevice>().WithMany().HasForeignKey(l => l.DeviceId).OnDelete(DeleteBehavior.Restrict);
    }
}