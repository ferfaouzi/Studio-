"""Writes a tiny llama-architecture GGUF with RANDOM weights.

It is not a real model and its output is noise. It exists so that CI can run
the app's real llama.cpp pipeline (download, SHA-256 check, load, streamed
generation, cancel) without downloading gigabytes. Usage:
    pip install gguf numpy && python scripts/make_test_gguf.py out.gguf
"""
import sys, numpy as np, gguf
out=sys.argv[1]; rng=np.random.default_rng(0)
toks=["<unk>","<s>","</s>"]+[f"<0x{i:02X}>" for i in range(256)]
types=[2,3,3]+[6]*256
extra=["▁"]+[chr(c) for c in range(97,123)]+["▁"+w for w in "the code app def print return class import".split()]
toks+=extra; types+=[1]*len(extra)
V=len(toks); E=64; L=2; H=4; FF=128
w=gguf.GGUFWriter(out,"llama")
w.add_name("tiny-random-test (RANDOM WEIGHTS, NOT A REAL MODEL)")
w.add_context_length(4096); w.add_embedding_length(E); w.add_block_count(L)
w.add_feed_forward_length(FF); w.add_head_count(H); w.add_head_count_kv(H)
w.add_rope_dimension_count(E//H); w.add_layer_norm_rms_eps(1e-5); w.add_vocab_size(V)
w.add_file_type(gguf.LlamaFileType.ALL_F32)
w.add_tokenizer_model("llama"); w.add_token_list(toks)
w.add_token_scores([0.0]*259+[-float(i) for i in range(len(extra))]); w.add_token_types(types)
w.add_bos_token_id(1); w.add_eos_token_id(2); w.add_unk_token_id(0); w.add_add_bos_token(True)
w.add_chat_template("{% for m in messages %}<|{{ m['role'] }}|>{{ m['content'] }}\n{% endfor %}{% if add_generation_prompt %}<|assistant|>{% endif %}")
r=lambda *s:(rng.standard_normal(s)*0.02).astype(np.float32)
w.add_tensor("token_embd.weight",r(V,E)); w.add_tensor("output_norm.weight",np.ones(E,np.float32)); w.add_tensor("output.weight",r(V,E))
for i in range(L):
    p=f"blk.{i}."
    w.add_tensor(p+"attn_norm.weight",np.ones(E,np.float32))
    for n in ["attn_q","attn_k","attn_v","attn_output"]: w.add_tensor(p+n+".weight",r(E,E))
    w.add_tensor(p+"ffn_norm.weight",np.ones(E,np.float32))
    w.add_tensor(p+"ffn_gate.weight",r(FF,E)); w.add_tensor(p+"ffn_up.weight",r(FF,E)); w.add_tensor(p+"ffn_down.weight",r(E,FF))
w.write_header_to_file(); w.write_kv_data_to_file(); w.write_tensors_to_file(); w.close()
