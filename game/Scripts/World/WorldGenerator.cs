using System.Collections.Generic;
using Godot;

namespace Lumen.World;

/// <summary>
/// Seeded procedural dressing of the dark world: basalt column clusters (ancient ruins with dormant
/// runes), faceted boulders, pebbles and glowing crystal clusters (future SSVEP/cVEP targets).
/// Everything is batched into a few MultiMeshes. Runs in the editor too ([Tool]) so the scene looks
/// the same when opened; generated nodes are never saved into the scene file.
/// </summary>
[Tool]
public partial class WorldGenerator : Node3D
{
    public sealed record CrystalCluster(string Id, Vector3 Position, Color Color);

    private int _seed = 20261108;

    [Export]
    public int Seed
    {
        get => _seed;
        set
        {
            _seed = value;
            if (IsInsideTree()) Generate();
        }
    }

    [Export] public Material? RockMaterial { get; set; }
    [Export] public Material? ColumnMaterial { get; set; }
    [Export] public Material? CrystalMaterial { get; set; }
    [Export] public int ColumnClusters { get; set; } = 22;
    [Export] public int BoulderCount { get; set; } = 220;
    [Export] public int PebbleCount { get; set; } = 1400;
    [Export] public int CrystalClusters { get; set; } = 9;
    [Export] public Color CrystalCyan { get; set; } = new(0.30f, 0.84f, 1.0f);
    [Export] public Color CrystalViolet { get; set; } = new(0.62f, 0.45f, 1.0f);

    public IReadOnlyList<CrystalCluster> Crystals => _crystals;

    private readonly List<CrystalCluster> _crystals = new();
    private readonly List<(Vector2 Center, float Radius)> _occupied = new();
    private const string GeneratedMeta = "lumen_generated";

    public override void _Ready() => Generate();

    public void Generate()
    {
        foreach (Node child in GetChildren())
        {
            if (!child.HasMeta(GeneratedMeta)) continue;
            RemoveChild(child);
            child.QueueFree();
        }
        _crystals.Clear();
        _occupied.Clear();

        var rng = new RandomNumberGenerator { Seed = (ulong)(uint)_seed };
        BuildColumns(rng);
        BuildCrystals(rng);
        BuildRocks(rng);
    }

    // ------------------------------------------------------------------ helpers

    private static float BandDistance(Vector2 p) => Mathf.Abs(p.Length() - WorldConfig.PathRadius);

    private static Vector2 RandomInDisk(RandomNumberGenerator rng, float rMin, float rMax)
    {
        float r = Mathf.Sqrt(Mathf.Lerp(rMin * rMin, rMax * rMax, rng.Randf()));
        float a = rng.Randf() * Mathf.Tau;
        return new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * r;
    }

    private bool IsOccupied(Vector2 p, float margin)
    {
        foreach (var (c, r) in _occupied)
            if (p.DistanceTo(c) < r + margin) return true;
        return false;
    }

    private static Basis Tilt(RandomNumberGenerator rng, float maxDegrees)
    {
        float a = rng.Randf() * Mathf.Tau;
        var axis = new Vector3(Mathf.Cos(a), 0f, Mathf.Sin(a));
        return new Basis(axis, Mathf.DegToRad(rng.RandfRange(0f, maxDegrees)));
    }

    private void AddMultiMesh(string name, Mesh mesh, Material? material, List<(Transform3D Xform, Color Custom)> items)
    {
        var mm = new MultiMesh
        {
            TransformFormat = MultiMesh.TransformFormatEnum.Transform3D,
            UseCustomData = true,
            Mesh = mesh,
        };
        mm.InstanceCount = items.Count;
        for (int i = 0; i < items.Count; i++)
        {
            mm.SetInstanceTransform(i, items[i].Xform);
            mm.SetInstanceCustomData(i, items[i].Custom);
        }
        var mmi = new MultiMeshInstance3D
        {
            Name = name,
            Multimesh = mm,
            MaterialOverride = material,
            CastShadow = GeometryInstance3D.ShadowCastingSetting.On,
        };
        mmi.SetMeta(GeneratedMeta, true);
        AddChild(mmi);
    }

    // ------------------------------------------------------------------ basalt columns

    private void BuildColumns(RandomNumberGenerator rng)
    {
        var mesh = new CylinderMesh
        {
            TopRadius = 0.5f, BottomRadius = 0.5f, Height = 1f,
            RadialSegments = 6, Rings = 1, CapTop = true, CapBottom = false,
        };
        var items = new List<(Transform3D, Color)>();
        const float spacing = 1.0f;
        float sqrt3 = Mathf.Sqrt(3f);

        for (int c = 0, guard = 0; c < ColumnClusters && guard < 2000; guard++)
        {
            float radius = rng.RandfRange(1.8f, 4.6f);
            Vector2 center;
            if (c % 3 != 2)
            {
                // Two thirds of the ruins line the wisp's route so they are actually discovered.
                float a = rng.Randf() * Mathf.Tau;
                float side = rng.Randf() < 0.5f ? -1f : 1f;
                float rr = WorldConfig.PathRadius + side * (WorldConfig.CorridorHalfWidth + radius + rng.RandfRange(0f, 6f));
                center = new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * rr;
            }
            else
            {
                center = RandomInDisk(rng, 6f, WorldConfig.WorldRadius - 6f);
            }
            if (BandDistance(center) < WorldConfig.CorridorHalfWidth + radius) continue;
            if (IsOccupied(center, radius + 5f)) continue;
            _occupied.Add((center, radius));
            c++;

            float maxH = rng.RandfRange(2.2f, 7.5f);
            float yaw = rng.Randf() * Mathf.Tau;
            var rot = new Basis(Vector3.Up, yaw);
            int n = Mathf.CeilToInt(radius / spacing) + 1;

            for (int q = -n; q <= n; q++)
            for (int r = -n; r <= n; r++)
            {
                var local = new Vector2((q + r * 0.5f) * spacing, r * sqrt3 * 0.5f * spacing);
                float dist = local.Length();
                if (dist > radius * rng.RandfRange(0.8f, 1.15f)) continue;
                if (rng.Randf() < 0.12f) continue; // missing columns keep it ruined, not tiled

                float falloff = 1f - Mathf.Pow(dist / radius, 2f) * 0.75f;
                float h = maxH * falloff * rng.RandfRange(0.55f, 1.1f);
                if (rng.Randf() < 0.15f) h *= rng.RandfRange(0.15f, 0.35f); // broken stumps
                h = Mathf.Max(h, 0.25f);

                Vector3 pos3 = rot * new Vector3(local.X, 0f, local.Y);
                Vector3 origin = new(center.X + pos3.X, 0f, center.Y + pos3.Z);
                Basis tilt = dist > radius * 0.6f ? Tilt(rng, 7f) : Tilt(rng, 1.5f);
                float w = rng.RandfRange(0.92f, 1.04f);
                Basis basis = tilt * rot * Basis.FromScale(new Vector3(w, h, w));
                origin += tilt * (Vector3.Up * (h * 0.5f - 0.15f));

                float rune = rng.Randf() < 0.35f && h > 1.2f ? 1f : 0f;
                items.Add((new Transform3D(basis, origin), new Color(rng.Randf(), 0f, rune, 0f)));
            }
        }
        AddMultiMesh("BasaltColumns", mesh, ColumnMaterial, items);
    }

    // ------------------------------------------------------------------ boulders and pebbles

    private void BuildRocks(RandomNumberGenerator rng)
    {
        var mesh = new SphereMesh { Radius = 1f, Height = 2f, RadialSegments = 10, Rings = 6 };
        var items = new List<(Transform3D, Color)>();
        var placed = new List<(Vector2 P, float R)>();

        for (int i = 0, guard = 0; i < BoulderCount && guard < BoulderCount * 40; guard++)
        {
            Vector2 p;
            float pick = rng.Randf();
            if (_occupied.Count > 0 && pick < 0.35f)
            {
                // Rubble gathers around the ruins.
                var (c, r) = _occupied[rng.RandiRange(0, _occupied.Count - 1)];
                float a = rng.Randf() * Mathf.Tau;
                p = c + new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * (r + rng.RandfRange(0.6f, 3.5f));
            }
            else if (pick < 0.65f)
            {
                // Scatter along the route, both sides.
                float a = rng.Randf() * Mathf.Tau;
                float rr = WorldConfig.PathRadius + rng.RandfRange(-WorldConfig.CorridorHalfWidth - 4f, WorldConfig.CorridorHalfWidth + 4f);
                p = new Vector2(Mathf.Cos(a), Mathf.Sin(a)) * rr;
            }
            else
            {
                p = RandomInDisk(rng, 3f, WorldConfig.WorldRadius);
            }

            float u = rng.Randf();
            float s = Mathf.Lerp(0.3f, 1.7f, u * u);
            if (BandDistance(p) < 0.6f + s * 1.2f) continue;     // low enough for the wisp to pass over; big ones stay aside
            if (IsOccupied(p, s * 0.6f)) continue;               // not inside a column cluster
            bool overlaps = false;
            foreach (var (q, qr) in placed)
                if (p.DistanceTo(q) < (s + qr) * 0.9f) { overlaps = true; break; }
            if (overlaps) continue;
            placed.Add((p, s));
            i++;

            var scale = new Vector3(s * rng.RandfRange(0.9f, 1.4f), s * rng.RandfRange(0.5f, 0.85f), s * rng.RandfRange(0.9f, 1.3f));
            Basis basis = Tilt(rng, 14f) * new Basis(Vector3.Up, rng.Randf() * Mathf.Tau) * Basis.FromScale(scale);
            var origin = new Vector3(p.X, scale.Y * rng.RandfRange(0.15f, 0.4f), p.Y);
            items.Add((new Transform3D(basis, origin), new Color(rng.Randf(), 1f, 0f, 0f)));
        }

        for (int i = 0; i < PebbleCount; i++)
        {
            Vector2 p = RandomInDisk(rng, 1f, WorldConfig.WorldRadius);
            if (IsOccupied(p, 0f)) continue;
            float s = Mathf.Lerp(0.04f, 0.2f, Mathf.Pow(rng.Randf(), 2f));
            var scale = new Vector3(s * rng.RandfRange(0.9f, 1.5f), s * rng.RandfRange(0.4f, 0.8f), s * rng.RandfRange(0.9f, 1.4f));
            Basis basis = new Basis(Vector3.Up, rng.Randf() * Mathf.Tau) * Basis.FromScale(scale);
            items.Add((new Transform3D(basis, new Vector3(p.X, scale.Y * 0.3f, p.Y)), new Color(rng.Randf(), 1f, 0f, 0f)));
        }

        AddMultiMesh("Rocks", mesh, RockMaterial, items);
    }

    // ------------------------------------------------------------------ crystals

    private void BuildCrystals(RandomNumberGenerator rng)
    {
        var mesh = new CylinderMesh
        {
            TopRadius = 0.0f, BottomRadius = 0.2f, Height = 1f,
            RadialSegments = 6, Rings = 2, CapTop = false, CapBottom = false,
        };
        var items = new List<(Transform3D, Color)>();

        for (int c = 0; c < CrystalClusters; c++)
        {
            Vector2 center = Vector2.Zero;
            for (int attempt = 0; attempt < 30; attempt++)
            {
                float angle = (c + rng.RandfRange(-0.3f, 0.3f)) / CrystalClusters * Mathf.Tau;
                float side = rng.Randf() < 0.5f ? -1f : 1f;
                float radial = WorldConfig.PathRadius + side * rng.RandfRange(5.5f, 8.5f);
                center = new Vector2(Mathf.Cos(angle), Mathf.Sin(angle)) * radial;
                if (!IsOccupied(center, 1.5f)) break;
            }
            float hue = (c % 2 == 0 ? 0f : 1f) + rng.RandfRange(-0.12f, 0.12f);
            hue = Mathf.Clamp(hue, 0f, 1f);
            Color color = CrystalCyan.Lerp(CrystalViolet, hue);
            var basePos = new Vector3(center.X, 0f, center.Y);

            int shards = rng.RandiRange(5, 9);
            float tallest = rng.RandfRange(1.6f, 2.6f);
            for (int s = 0; s < shards; s++)
            {
                bool core = s == 0;
                float a = rng.Randf() * Mathf.Tau;
                var offset = core ? Vector3.Zero : new Vector3(Mathf.Cos(a), 0f, Mathf.Sin(a)) * rng.RandfRange(0.15f, 0.7f);
                float h = core ? tallest : tallest * rng.RandfRange(0.3f, 0.75f);
                float w = rng.RandfRange(0.7f, 1.25f) * (core ? 1.25f : 1f);

                Vector3 outward = offset.LengthSquared() > 1e-4f ? offset.Normalized() : Vector3.Right;
                float tilt = core ? rng.RandfRange(0f, 8f) : rng.RandfRange(12f, 38f);
                Vector3 up = (Vector3.Up + outward * Mathf.Tan(Mathf.DegToRad(tilt))).Normalized();
                Vector3 axis = Vector3.Up.Cross(up);
                Basis align = axis.LengthSquared() > 1e-6f ? new Basis(axis.Normalized(), Vector3.Up.AngleTo(up)) : Basis.Identity;
                Basis basis = align * new Basis(Vector3.Up, rng.Randf() * Mathf.Tau) * Basis.FromScale(new Vector3(w, h, w));
                Vector3 origin = basePos + offset + up * (h * 0.5f - 0.12f);
                items.Add((new Transform3D(basis, origin), new Color(hue, rng.Randf(), c, 0f))); // z = cluster index (StimulusEngine)
            }

            var light = new OmniLight3D
            {
                Name = $"CrystalLight{c}",
                Position = basePos + Vector3.Up * 0.9f,
                LightColor = color,
                LightEnergy = 0.7f,
                OmniRange = 5.5f,
                OmniAttenuation = 1.6f,
                LightVolumetricFogEnergy = 0.7f,
                LightSpecular = 0.4f,
                ShadowEnabled = false,
            };
            light.SetMeta(GeneratedMeta, true);
            AddChild(light);

            _crystals.Add(new CrystalCluster($"crystal_{c}", basePos, color));
            _occupied.Add((center, 1.2f));
        }

        AddMultiMesh("Crystals", mesh, CrystalMaterial, items);
    }
}
