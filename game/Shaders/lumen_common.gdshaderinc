// Lumen — shared shader code: world-state globals (set from LumenWorld.cs), noise, reveal, pulse.

global uniform vec3 wisp_position;
global uniform float reveal_radius;
global uniform float lumen_calm;
global uniform vec3 pulse_origin;
global uniform float pulse_radius;
global uniform float pulse_intensity;

float lm_hash12(vec2 p) {
	vec3 p3 = fract(vec3(p.xyx) * 0.1031);
	p3 += dot(p3, p3.yzx + 33.33);
	return fract((p3.x + p3.y) * p3.z);
}

float lm_hash13(vec3 p3) {
	p3 = fract(p3 * 0.1031);
	p3 += dot(p3, p3.zyx + 31.32);
	return fract((p3.x + p3.y) * p3.z);
}

float lm_noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	vec2 u = f * f * (3.0 - 2.0 * f);
	float a = lm_hash12(i);
	float b = lm_hash12(i + vec2(1.0, 0.0));
	float c = lm_hash12(i + vec2(0.0, 1.0));
	float d = lm_hash12(i + vec2(1.0, 1.0));
	return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float lm_noise3(vec3 p) {
	vec3 i = floor(p);
	vec3 f = fract(p);
	vec3 u = f * f * (3.0 - 2.0 * f);
	float n000 = lm_hash13(i);
	float n100 = lm_hash13(i + vec3(1.0, 0.0, 0.0));
	float n010 = lm_hash13(i + vec3(0.0, 1.0, 0.0));
	float n110 = lm_hash13(i + vec3(1.0, 1.0, 0.0));
	float n001 = lm_hash13(i + vec3(0.0, 0.0, 1.0));
	float n101 = lm_hash13(i + vec3(1.0, 0.0, 1.0));
	float n011 = lm_hash13(i + vec3(0.0, 1.0, 1.0));
	float n111 = lm_hash13(i + vec3(1.0, 1.0, 1.0));
	return mix(mix(mix(n000, n100, u.x), mix(n010, n110, u.x), u.y),
	           mix(mix(n001, n101, u.x), mix(n011, n111, u.x), u.y), u.z);
}

float lm_fbm(vec2 p) {
	float v = 0.0;
	float a = 0.5;
	mat2 r = mat2(vec2(0.8, 0.6), vec2(-0.6, 0.8));
	for (int i = 0; i < 5; i++) {
		v += a * lm_noise(p);
		p = r * p * 2.03 + vec2(17.0, 9.2);
		a *= 0.5;
	}
	return v / 0.96875;
}

// 1 inside the wisp's revealed area, 0 in the dark. The edge breathes with slow noise,
// so darkness looks like it is creeping rather than a hard circle.
float lm_reveal(vec3 wpos) {
	float d = distance(wpos.xz, wisp_position.xz);
	float wob = lm_noise(wpos.xz * 0.32 + vec2(TIME * 0.05, -TIME * 0.04)) - 0.5;
	float edge = max(reveal_radius * (1.0 + wob * 0.6), 0.5);
	return 1.0 - smoothstep(edge * 0.4, edge, d);
}

// Expanding blink pulse: a bright band at pulse_radius with a faint afterglow inside.
float lm_pulse(vec3 wpos, float width) {
	float d = distance(wpos.xz, pulse_origin.xz);
	float x = (d - pulse_radius) / width;
	float inner = d < pulse_radius ? exp(-(pulse_radius - d) * 0.45) * 0.12 : 0.0;
	return (exp(-x * x) + inner) * pulse_intensity;
}

// Anti-aliased contour line of a scalar field with a constant WORLD-space width (metres),
// so veins stay thin hairlines instead of swelling into blobs where the field is flat.
// Fragment stage only (uses derivatives).
float lm_contour(float f, vec2 world_xz, float width) {
	float g = max(length(vec2(dFdx(f), dFdy(f))), 1e-6);
	float px_world = max(length(dFdx(world_xz)), length(dFdy(world_xz)));
	float d_world = abs(f) / g * px_world;
	float line = 1.0 - smoothstep(width * 0.25, width, d_world);
	return line * clamp(width / max(px_world * 1.5, 1e-5), 0.0, 1.0);
}

// Faceted (flat) normal from screen-space derivatives of the view-space position.
vec3 lm_flat_normal(vec3 vertex_view) {
	vec3 n = normalize(cross(dFdx(vertex_view), dFdy(vertex_view)));
	return dot(n, -vertex_view) < 0.0 ? -n : n;
}
