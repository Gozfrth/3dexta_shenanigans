import os
import sys
import yaml
import torch
import datetime
import pickle

from flask import Flask, request, jsonify
from flask_cors import CORS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(BASE_DIR)
sys.path.append("..")
sys.path.append("/".join(os.path.abspath(__file__).split("/")[:-2]))

from CadSeqProc.cad_sequence import CADSequence
from CadSeqProc.utility.macro import *
from Cad_VLM.models.text2cad import Text2CAD


# -------------------------
# Constants
# -------------------------

CONFIG_PATH = "config/inference_user_input.yaml"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


# -------------------------
# Load config
# -------------------------

def parse_config_file(config_file):
    with open(config_file, "r") as file:
        return yaml.safe_load(file)


config = parse_config_file(CONFIG_PATH)


# -------------------------
# Load model (ONCE)
# -------------------------

cad_config = config["cad_decoder"]
cad_config["cad_seq_len"] = MAX_CAD_SEQUENCE_LENGTH

model = Text2CAD(
    text_config=config["text_encoder"],
    cad_config=cad_config
).to(DEVICE)

checkpoint_file = config["test"]["checkpoint_path"]

if checkpoint_file:
    checkpoint = torch.load(checkpoint_file, map_location=DEVICE)

    pretrained_dict = {}
    for key, value in checkpoint["model_state_dict"].items():
        if key.split(".")[0] == "module":
            pretrained_dict[".".join(key.split(".")[1:])] = value
        else:
            pretrained_dict[key] = value

    model.load_state_dict(pretrained_dict, strict=False)

model.eval()


# -------------------------
# Flask API
# -------------------------

app = Flask(__name__)
CORS(app)


def generate_cad(prompt):
    now = datetime.datetime.now().strftime("%H-%M-%S")
    log_dir = os.path.join("outputs", now)

    os.makedirs(log_dir, exist_ok=True)

    with torch.no_grad():

        pred = model.test_decode(
            texts=[prompt],
            maxlen=MAX_CAD_SEQUENCE_LENGTH,
            nucleus_prob=0,
            topk_index=1,
            device=DEVICE
        )

        cad_vec = pred["cad_vec"][0].cpu().numpy()

        CADSequence.from_vec(
            cad_vec,
            bit=N_BIT,
            post_processing=True
        ).save_stp("pred", log_dir)

        step_path = os.path.abspath(os.path.join(log_dir, "pred.step"))

        with open(os.path.join(log_dir, "output.pkl"), "wb") as f:
            pickle.dump({
                "prompt": prompt,
                "cad_vec": cad_vec.tolist()
            }, f)

    return step_path


@app.route("/text2cad", methods=["POST"])
def text2cad():

    data = request.json

    if not data or "prompt" not in data:
        return jsonify({"error": "prompt required"}), 400

    prompt = data["prompt"]

    try:
        step_file = generate_cad(prompt)

        return jsonify({
            "success": True,
            "step_file": step_file
        })

    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# -------------------------
# Run server
# -------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5002)