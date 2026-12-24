"""Speed patch for Breeze-TTS-2.cpp v0.1.7 (Apache 2.0), applied by build_voice.ps1 before compiling.

The original rebuilds the backbone's compute graph for every frame of sound, so CUDA cannot replay it. This adds one fixed
graph per context size for the case the game uses (one line at a time, with or without guidance): a permanent key/value cache that is
written by row index, flash attention, and the audio embedding in the same graph. The depth decoder gets the same attention
and a permanent cache.      python patch_breeze.py <source dir>
"""
import os
import sys


def sub(path, pairs):
    s = open(path, encoding="utf-8").read()
    for a, b in pairs:
        if s.count(a) != 1:
            raise SystemExit("%s changed: %r found %d times" % (path, a[:60], s.count(a)))
        s = s.replace(a, b)
    open(path, "w", encoding="utf-8", newline="\n").write(s)


def main():
    r = sys.argv[1]
    f = lambda *p: os.path.join(r, *p)
    sub(f("include", "breeze", "common.h"), [
        ("void init(Backend & be, int n_layer, int head_dim, int n_kv_head, int max_seq, int n_branch = 1);",
         "void init(Backend & be, int n_layer, int head_dim, int n_kv_head, int max_seq, int n_branch = 1,\n"
         "              ggml_type type = GGML_TYPE_F32);")])
    sub(f("src", "common.cpp"), [
        ("void KVCache::init(Backend & be, int n_layer, int hd, int nkv, int ms, int nb) {",
         "void KVCache::init(Backend & be, int n_layer, int hd, int nkv, int ms, int nb, ggml_type type) {"),
        ("k[i] = ggml_new_tensor_3d(ctx, GGML_TYPE_F32, hd", "k[i] = ggml_new_tensor_3d(ctx, type, hd"),
        ("v[i] = ggml_new_tensor_3d(ctx, GGML_TYPE_F32, hd", "v[i] = ggml_new_tensor_3d(ctx, type, hd")])
    sub(f("include", "breeze", "backbone.h"), [
        ("    void free() { kv.free(); }\n", "    int shared = 0;            // 1 or 2: borrows a permanent cache of the fixed step graph\n    void free();\n"),
        ("// one row per state,", "// one frame for one state, or for a guided pair, with the shared caches: replays a fixed graph\n"
         "std::vector<StepOut> backbone_step(BreezeModel & m, const std::vector<BackboneState *> & st, const std::vector<int> & frame);\n\n// one row per state,")])
    sub(f("src", "backbone.cpp"), [
        ('#include <cmath>\n#include <string>\n', '#include <algorithm>\n#include <cmath>\n#include <map>\n#include <memory>\n#include <stdexcept>\n#include <string>\n'),
        ('''    free();
    kv.init(m.backend, m.cfg.bb.n_layer, m.cfg.bb.head_dim, m.cfg.bb.n_kv_head, max_seq);
    pos = 0;
}
''', '''    free();
    pos = 0;
    auto & p = fast_pool();
    const int at = !p.used[0] ? 0 : !p.used[1] ? 1 : -1;
    if (max_seq <= FAST_CTX && at >= 0 && std::string(m.backend.name()).find("CUDA") == 0) {
        if (!p.ready[at]) p.kv[at].init(m.backend, m.cfg.bb.n_layer, m.cfg.bb.head_dim, m.cfg.bb.n_kv_head, FAST_CTX, 1, GGML_TYPE_F16);
        p.ready[at] = p.used[at] = true;
        shared = at + 1;
        kv = p.kv[at];
        return;
    }
    kv.init(m.backend, m.cfg.bb.n_layer, m.cfg.bb.head_dim, m.cfg.bb.n_kv_head, max_seq);
}

void BackboneState::free() {
    if (shared) {
        kv = KVCache();
        fast_pool().used[shared - 1] = false;
        shared = 0;
    } else {
        kv.free();
    }
}
'''),
        ('void BackboneState::init(BreezeModel & m, int max_seq) {', '''static constexpr int FAST_CTX = 1024;

struct FastStep {
    std::unique_ptr<Graph> g;
    ggml_tensor * codes = nullptr, * hidden = nullptr, * logits = nullptr, * pos = nullptr;
    std::vector<ggml_tensor *> slot, mask;
};

struct FastPool {
    KVCache kv[2];
    bool ready[2] = { false, false }, used[2] = { false, false };
    std::map<int, FastStep> steps;          // window * 4 + which caches
};

// lives as long as the process: one model, one line at a time
static FastPool & fast_pool() {
    static FastPool * p = new FastPool;
    return *p;
}

void BackboneState::init(BreezeModel & m, int max_seq) {'''),
        ('StepOut backbone_run(BreezeModel & m, BackboneState & st,', '''static FastStep build_fast_step(BreezeModel & m, const std::vector<BackboneState *> & st, int window) {
    const BackboneConfig & c = m.cfg.bb;
    const float scale = 1.0f / std::sqrt((float) c.head_dim);
    const int rows = (int) st.size();
    FastStep f;
    f.g = std::make_unique<Graph>(8192);
    Graph & g = *f.g;
    ggml_context * ctx = g.ctx;
    f.codes = g.input_i32(std::vector<int32_t>(m.cfg.num_codebooks), m.cfg.num_codebooks);
    f.pos = g.input_i32(std::vector<int32_t>(rows), rows);
    for (int r = 0; r < rows; r++) {
        f.slot.push_back(g.input_i32(std::vector<int32_t>(1), 1));
        ggml_tensor * mask = ggml_new_tensor_2d(ctx, GGML_TYPE_F16, window, 1);
        ggml_set_input(mask);
        ggml_set_output(mask);
        f.mask.push_back(mask);
    }
    ggml_tensor * x = build_audio_embed(ctx, m, f.codes, 1);
    if (rows == 2) x = ggml_concat(ctx, x, x, 1);
    const int hd = c.head_dim, row = c.head_dim * c.n_kv_head;
    for (int il = 0; il < c.n_layer; il++) {
        const std::string p = "bb.blk." + std::to_string(il);
        ggml_tensor * h = rms_norm(ctx, x, m.w(p + ".attn_norm.weight"), c.rms_eps);
        ggml_tensor * q = ggml_reshape_3d(ctx, linear(ctx, m.w(p + ".attn_q.weight"), h), hd, c.n_head, rows);
        ggml_tensor * k = ggml_reshape_3d(ctx, linear(ctx, m.w(p + ".attn_k.weight"), h), hd, c.n_kv_head, rows);
        ggml_tensor * v = ggml_reshape_3d(ctx, linear(ctx, m.w(p + ".attn_v.weight"), h), hd, c.n_kv_head, rows);
        q = rms_norm(ctx, q, m.w(p + ".attn_q_norm.weight"), c.rms_eps);
        k = rms_norm(ctx, k, m.w(p + ".attn_k_norm.weight"), c.rms_eps);
        q = ggml_rope_ext(ctx, q, f.pos, nullptr, hd, GGML_ROPE_TYPE_NEOX, 0, c.rope_theta, 1.0f, 0.0f, 1.0f, 0.0f, 0.0f);
        k = ggml_rope_ext(ctx, k, f.pos, nullptr, hd, GGML_ROPE_TYPE_NEOX, 0, c.rope_theta, 1.0f, 0.0f, 1.0f, 0.0f, 0.0f);
        ggml_tensor * a = nullptr;
        for (int r = 0; r < rows; r++) {
            auto put = [&](ggml_tensor * cache, ggml_tensor * cur) {
                cur = rows == 1 ? ggml_reshape_2d(ctx, cur, row, 1) : ggml_view_2d(ctx, cur, row, 1, cur->nb[2], (size_t) r * cur->nb[2]);
                g.write(ggml_set_rows(ctx, ggml_reshape_2d(ctx, cache, row, cache->ne[2]), cur, f.slot[r]));
                auto * all = ggml_view_3d(ctx, cache, hd, c.n_kv_head, window, cache->nb[1], cache->nb[2], 0);
                return ggml_permute(ctx, all, 0, 2, 1, 3);
            };
            ggml_tensor * kp = put(st[r]->kv.k[il], k), * vp = put(st[r]->kv.v[il], v);
            ggml_tensor * qr = rows == 1 ? q : ggml_view_3d(ctx, q, hd, c.n_head, 1, q->nb[1], q->nb[2], (size_t) r * q->nb[2]);
            ggml_tensor * one = ggml_flash_attn_ext(ctx, ggml_permute(ctx, qr, 0, 2, 1, 3), kp, vp, f.mask[r], scale, 0.0f, 0.0f);
            one = ggml_reshape_2d(ctx, one, hd * c.n_head, 1);
            a = a ? ggml_concat(ctx, a, one, 1) : one;
        }
        x = ggml_add(ctx, x, linear(ctx, m.w(p + ".attn_output.weight"), a));
        h = rms_norm(ctx, x, m.w(p + ".ffn_norm.weight"), c.rms_eps);
        h = swiglu_ffn(ctx, h, m.w(p + ".ffn_gate.weight"), m.w(p + ".ffn_up.weight"), m.w(p + ".ffn_down.weight"));
        x = ggml_add(ctx, x, h);
    }
    x = rms_norm(ctx, x, m.w("bb.output_norm.weight"), c.rms_eps);
    f.hidden = x;
    f.logits = linear(ctx, m.w("bb.lm_head.weight"), x);
    ggml_set_output(x);
    g.write(x);
    g.prepare(m.backend, f.logits);
    return f;
}

std::vector<StepOut> backbone_step(BreezeModel & m, const std::vector<BackboneState *> & st, const std::vector<int> & frame) {
    const int rows = (int) st.size();
    int far = 0, which = 0;
    for (auto * s : st) { far = std::max(far, s->pos); which = which * 3 + s->shared; }
    if (far >= FAST_CTX) throw std::runtime_error("the line is too long");
    const int window = far < 256 ? 256 : far < 512 ? 512 : FAST_CTX;
    auto & steps = fast_pool().steps;
    auto it = steps.find(window * 16 + which);
    if (it == steps.end()) it = steps.emplace(window * 16 + which, build_fast_step(m, st, window)).first;
    FastStep & f = it->second;
    std::vector<int32_t> idx(frame.size()), pos;
    for (size_t cb = 0; cb < frame.size(); cb++) idx[cb] = frame[cb] + (int) cb * m.cfg.audio_vocab_size;
    ggml_backend_tensor_set(f.codes, idx.data(), 0, idx.size() * sizeof(int32_t));
    for (int r = 0; r < rows; r++) {
        const int32_t at = st[r]->pos;
        pos.push_back(at);
        std::vector<uint16_t> mask(window, 0xFC00);             // half precision -inf
        std::fill(mask.begin(), mask.begin() + at + 1, (uint16_t) 0);
        ggml_backend_tensor_set(f.slot[r], &at, 0, sizeof(at));
        ggml_backend_tensor_set(f.mask[r], mask.data(), 0, mask.size() * sizeof(uint16_t));
        st[r]->pos++;
    }
    ggml_backend_tensor_set(f.pos, pos.data(), 0, pos.size() * sizeof(int32_t));
    f.g->replay(m.backend);
    const auto hidden = tensor_to_f32(f.hidden), logits = tensor_to_f32(f.logits);
    const size_t nh = hidden.size() / rows, nl = logits.size() / rows;
    std::vector<StepOut> out(rows);
    for (int r = 0; r < rows; r++) {
        out[r].hidden.assign(hidden.begin() + r * nh, hidden.begin() + (r + 1) * nh);
        out[r].logits.assign(logits.begin() + r * nl, logits.begin() + (r + 1) * nl);
    }
    return out;
}

StepOut backbone_run(BreezeModel & m, BackboneState & st,''')])
    sub(f("src", "depth_decoder.cpp"), [
        ("ggml_tensor * pos, ggml_tensor * ff, ggml_tensor * mask, int n, KvFn && kv) {",
         "ggml_tensor * pos, ggml_tensor * ff, ggml_tensor * mask, int n, KvFn && kv, bool flash = false) {"),
        ("    ggml_tensor * a = attention(ctx, q, kfull, vfull, mask, scale, c.n_head, c.n_kv_head);\n",
         "    ggml_tensor * a = nullptr;\n"
         "    if (flash) {\n"
         "        auto turn = [&](ggml_tensor * t) { return ggml_permute(ctx, t, 0, 2, 1, 3); };\n"
         "        a = ggml_flash_attn_ext(ctx, turn(q), turn(kfull), turn(vfull), mask, scale, 0.0f, 0.0f);\n"
         "        a = ggml_reshape_2d(ctx, a, c.head_dim * c.n_head, n);\n"
         "    } else {\n"
         "        a = attention(ctx, q, kfull, vfull, mask, scale, c.n_head, c.n_kv_head);\n"
         "    }\n"),
        ("    kv.init(m.backend, c.n_layer, c.head_dim, c.n_kv_head, nc + 1, n_branches);\n",
         "    kv.init(m.backend, c.n_layer, c.head_dim, c.n_kv_head, nc + 1, n_branches < 2 ? 2 : n_branches,\n"
         "            std::string(m.backend.name()).find(\"CUDA\") == 0 ? GGML_TYPE_F16 : GGML_TYPE_F32);\n"),
        ("    auto kv = [&](int il, ggml_tensor * k, ggml_tensor * v, ggml_tensor *& kf, ggml_tensor *& vf) {\n        kc[il] =",
         "    const bool flash = streams == 1 && r.n_branch == 1 && std::string(m.backend.name()).find(\"CUDA\") == 0;\n"
         "    int at = 0;\n"
         "    auto kv = [&](int il, ggml_tensor * k, ggml_tensor * v, ggml_tensor *& kf, ggml_tensor *& vf) {\n"
         "        if (flash) {\n"
         "            kf = cache_append(ctx, g, r.kv.k[il], k, at);\n"
         "            vf = cache_append(ctx, g, r.kv.v[il], v, at);\n"
         "            return;\n"
         "        }\n        kc[il] ="),
        ("ggml_tensor * mask = g.input_f32(build_branch_causal_mask(n_tok, total, start, rows), total, n_tok);",
         "ggml_tensor * mask = flash && rows == 1 && n_tok == 1 ? nullptr      // a single newest token sees everything\n"
         "                             : g.input_f32(build_branch_causal_mask(n_tok, total, start, rows), total, n_tok);"),
        ("        for (int il = 0; il < c.n_layer; il++)\n            x = dd_layer(ctx, m, x, il, pos, ff, mask, n_tok, kv);\n",
         "        at = start * rows;\n"
         "        if (mask && flash) mask = ggml_cast(ctx, mask, GGML_TYPE_F16);\n"
         "        for (int il = 0; il < c.n_layer; il++)\n            x = dd_layer(ctx, m, x, il, pos, ff, mask, n_tok, kv, flash);\n")])
    sub(f("src", "generation.cpp"), [
        ('''    const int hs = m.cfg.hidden_size;
    std::vector<float> ae = audio_embed_forward(m, all_frames, (int) live.size());
    std::vector<BackboneState *> states;''', '''    if (live.size() == 1 && live[0]->st_c.shared && (!live[0]->use_cfg || live[0]->st_u.shared)) {
        std::vector<BackboneState *> pair = { &live[0]->st_c };
        if (live[0]->use_cfg) pair.push_back(&live[0]->st_u);
        auto o = backbone_step(m, pair, all_frames);
        live[0]->tm.backbone += ms_since(tb);
        live[0]->after_backbone(std::move(o[0]), live[0]->use_cfg ? std::move(o[1]) : StepOut());
        const double wall1 = ms_since(t_step);
        auto & avg1 = live[0]->clock.frame_ms;
        avg1 = avg1 > 0 ? avg1 * 0.7 + (wall1 - live[0]->voc_step_ms) * 0.3 : wall1 - live[0]->voc_step_ms;
        auto & avg2 = pool.step_ms[step_rows];
        avg2 = avg2 > 0 ? avg2 * 0.7 + wall1 * 0.3 : wall1;
        return;
    }
    const int hs = m.cfg.hidden_size;
    std::vector<float> ae = audio_embed_forward(m, all_frames, (int) live.size());
    std::vector<BackboneState *> states;''')])
    print("patched " + r)


if __name__ == "__main__":
    main()
