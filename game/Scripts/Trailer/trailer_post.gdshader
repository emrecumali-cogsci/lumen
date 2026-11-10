// Lumen — trailer variant of Shaders/postfx.gdshader (same uniforms, written by LumenWorld/TrailerDirector).
// Differences: the vignette is shaped for a 9:16 portrait frame (an ellipse in screen UV, so the top and bottom are
// not crushed to black), and the grain is seeded from a frame-locked uniform (deterministic Movie Maker output).
shader_type canvas_item;

uniform sampler2D screen_tex : hint_screen_texture, filter_linear;
uniform float vignette : hint_range(0.0, 1.0) = 0.5;
uniform float grain : hint_range(0.0, 0.2) = 0.022;
uniform float aberration : hint_range(0.0, 0.01) = 0.0010;
uniform float fade : hint_range(0.0, 1.0) = 1.0;
uniform vec3 shadow_tint : source_color = vec3(0.004, 0.006, 0.014);
uniform float frame_seed = 0.0;
uniform float exposure = 1.0;

float h12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

void fragment() {
	vec2 uv = SCREEN_UV;
	vec2 c = uv - 0.5;
	// Portrait ellipse: 1.0 at the side edges' centre, ~0.8 at the top/bottom centre, ~1.28 in the corners.
	float r = length(c * vec2(1.0, 0.8)) / 0.5;
	vec2 off = c * aberration * r * 4.0;
	vec3 col = vec3(
		texture(screen_tex, uv + off).r,
		texture(screen_tex, uv).g,
		texture(screen_tex, uv - off).b) * exposure;

	float v = smoothstep(0.45 - vignette * 0.2, 1.35 - vignette * 0.3, r);
	col = mix(col, shadow_tint, v * (0.5 + vignette * 0.4));

	float g = h12(FRAGCOORD.xy + vec2(fract(frame_seed * 0.1373) * 1000.0, fract(frame_seed * 0.0711) * 500.0)) - 0.5;
	float luma = dot(col, vec3(0.299, 0.587, 0.114));
	col += g * grain * (0.35 + 0.65 * (1.0 - luma));

	COLOR = vec4(col * fade, 1.0);
}
