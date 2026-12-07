using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;
using MusicRecognition.Application;

namespace MusicRecognition.Infrastructure.Persistence.Configurations;

internal sealed class AgentDeviceConfiguration : IEntityTypeConfiguration<AgentDevice>
{
    public void Configure(EntityTypeBuilder<AgentDevice> builder)
    {
        builder.ToTable("AgentDevices");
        builder.HasKey(d => d.Id);
        builder.Property(d => d.Name).HasMaxLength(120);
        builder.Property(d => d.Owner).HasMaxLength(120);
        builder.Property(d => d.SecretHash).HasMaxLength(64).IsRequired();
        builder.Property(d => d.EngineVersion).HasMaxLength(64);
        builder.Property(d => d.Platform).HasMaxLength(64);
        builder.HasIndex(d => d.SecretHash).IsUnique();
        builder.HasIndex(d => d.Owner);
    }
}