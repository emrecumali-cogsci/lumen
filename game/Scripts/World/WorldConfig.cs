namespace Lumen.World;

/// <summary>Shared layout constants. The wisp cruises along a circular path around the world centre.</summary>
public static class WorldConfig
{
    /// <summary>Radius (m) of the wisp's cruising loop.</summary>
    public const float PathRadius = 30f;
    /// <summary>Outer radius (m) of generated content.</summary>
    public const float WorldRadius = 68f;
    /// <summary>Half-width (m) of the corridor kept free of tall obstacles.</summary>
    public const float CorridorHalfWidth = 6f;
}
