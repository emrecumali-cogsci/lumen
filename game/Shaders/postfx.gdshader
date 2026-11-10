// Lumen — final screen pass: calm-driven vignette (darkness closing in), subtle lens
// aberration, film grain (also dithers away banding in the deep shadows) and fade-in.
shader_type canvas_item;

uniform sampler2D screen_tex : hint_screen_texture, filter_linear;
uniform float vignette : hint_range(0.0, 1.0) = 0.5;
uniform float grain : hint_range(0.0, 0.2) = 0.028;
uniform float aberration : hint_range(0.0, 0.01) = 0.0012;
uniform float fade : hint_range(0.0, 1.0) = 1.0;
uniform vec3 shadow_tint : source_color = vec3(0.004, 0.006, 0.014);

float h12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

void fragment() {
	vec2 uv = SCREEN_UV;
	vec2 c = uv - 0.5;
	float aspect = SCREEN_PIXEL_SIZE.y / SCREEN_PIXEL_SIZE.x;
	float r = length(vec2(c.x * aspect, c.y)) / (0.5 * aspect);
	vec2 off = c * aberration * r * 4.0;
	vec3 col = vec3(
		texture(screen_tex, uv + off).r,
		texture(screen_tex, uv).g,
		texture(screen_tex, uv - off).b);

	float v = smoothstep(0.35 - vignette * 0.25, 1.15 - vignette * 0.35, r);
	col = mix(col, shadow_tint, v * (0.6 + vignette * 0.4));

	float g = h12(FRAGCOORD.xy + vec2(fract(TIME * 7.13) * 1000.0, fract(TIME * 3.71) * 500.0)) - 0.5;
	float luma = dot(col, vec3(0.299, 0.587, 0.114));
	col += g * grain * (0.35 + 0.65 * (1.0 - luma));

	COLOR = vec4(col * fade, 1.0);
}
