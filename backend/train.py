"""Training pipeline for the 36-class MNIST + EMNIST handwriting CNN."""

import os
import sys
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tensorflow as tf
from sklearn.model_selection import train_test_split
from tensorflow import keras

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.model import CLASSES, NUM_CLASSES, build_model

MODEL_SAVE_PATH = "model/saved_model.h5"
PLOT_DIR = "model/plots"
EPOCHS = 15
BATCH_SIZE = 128
VALIDATION_SPLIT = 0.15
MAX_SAMPLES_PER_CLASS = 6000
SEED = 42


def load_mnist_digits():
    """Load MNIST digits with labels mapped directly to 0-9."""
    print("[Data] Loading MNIST digits...")
    (x_train, y_train), (x_test, y_test) = keras.datasets.mnist.load_data()
    x_train = x_train.reshape(-1, 28, 28, 1).astype("float32") / 255.0
    x_test = x_test.reshape(-1, 28, 28, 1).astype("float32") / 255.0
    y_train = y_train.astype("int64")
    y_test = y_test.astype("int64")
    print(f"[Data] MNIST: {len(x_train)} train, {len(x_test)} test")
    return x_train, y_train, x_test, y_test


def _orient_emnist_image(img):
    """Fix EMNIST orientation to match normal upright handwriting."""
    img = np.squeeze(img).astype("float32") / 255.0
    img = np.transpose(img)
    img = np.fliplr(img)
    return img.reshape(28, 28, 1)


def load_emnist_letters():
    """Load EMNIST letters and map labels 1-26 to class indices 10-35."""
    print("[Data] Loading EMNIST letters...")
    try:
        import tensorflow_datasets as tfds

        ds_train = tfds.load(
            "emnist/letters",
            split="train",
            as_supervised=True,
            shuffle_files=True,
        )
        ds_test = tfds.load("emnist/letters", split="test", as_supervised=True)

        def extract(ds):
            images, labels = [], []
            for img, lbl in tfds.as_numpy(ds):
                label = int(lbl)
                if not 1 <= label <= 26:
                    continue
                images.append(_orient_emnist_image(img))
                labels.append(label + 9)
            return np.asarray(images, dtype="float32"), np.asarray(labels, dtype="int64")

        x_train, y_train = extract(ds_train)
        x_test, y_test = extract(ds_test)
        print(f"[Data] EMNIST letters: {len(x_train)} train, {len(x_test)} test")
        return x_train, y_train, x_test, y_test
    except Exception as exc:
        print(f"[Data] EMNIST unavailable ({exc}). Falling back to synthetic letters.")
        return _generate_synthetic_letters()


def _generate_synthetic_letters(samples_per_class=1200):
    """Fallback data for environments where tensorflow-datasets cannot fetch EMNIST."""
    import random
    from PIL import Image, ImageDraw, ImageFont, ImageFilter

    font_candidates = [
        "arial.ttf",
        "calibri.ttf",
        "times.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/times.ttf",
    ]

    fonts = []
    for path in font_candidates:
        try:
            fonts.append(path)
        except Exception:
            continue

    x_list, y_list = [], []
    for letter_idx, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
        label = letter_idx + 10
        for _ in range(samples_per_class):
            img = Image.new("L", (40, 40), 0)
            draw = ImageDraw.Draw(img)
            font_size = random.randint(19, 28)
            font = None
            for font_path in fonts:
                try:
                    font = ImageFont.truetype(font_path, font_size)
                    break
                except Exception:
                    continue
            if font is None:
                font = ImageFont.load_default()

            bbox = draw.textbbox((0, 0), letter, font=font)
            x = (40 - (bbox[2] - bbox[0])) // 2 + random.randint(-3, 3)
            y = (40 - (bbox[3] - bbox[1])) // 2 + random.randint(-3, 3)
            draw.text((x, y), letter, fill=255, font=font)
            img = img.rotate(random.uniform(-14, 14), fillcolor=0)
            img = img.filter(ImageFilter.GaussianBlur(radius=random.uniform(0, 0.35)))
            img = img.resize((28, 28), Image.Resampling.LANCZOS)
            x_list.append(np.asarray(img, dtype="float32").reshape(28, 28, 1) / 255.0)
            y_list.append(label)

    x_arr = np.asarray(x_list, dtype="float32")
    y_arr = np.asarray(y_list, dtype="int64")
    return train_test_split(
        x_arr,
        y_arr,
        test_size=0.15,
        random_state=SEED,
        stratify=y_arr,
    )


def _balance_classes(x, y, max_per_class=MAX_SAMPLES_PER_CLASS):
    """Cap each class to the same upper count so letters do not dominate digits."""
    rng = np.random.default_rng(SEED)
    selected = []
    for class_idx in range(NUM_CLASSES):
        idx = np.where(y == class_idx)[0]
        if idx.size == 0:
            raise ValueError(f"No samples found for class {class_idx} ({CLASSES[class_idx]})")
        take = min(idx.size, max_per_class)
        selected.extend(rng.choice(idx, size=take, replace=False).tolist())

    selected = np.asarray(selected)
    rng.shuffle(selected)
    return x[selected], y[selected]


def load_combined_dataset(additional_data=None):
    """Merge digits and letters with the canonical 0-35 label mapping."""
    x_digit_train, y_digit_train, x_digit_test, y_digit_test = load_mnist_digits()
    x_letter_train, y_letter_train, x_letter_test, y_letter_test = load_emnist_letters()

    x_train = np.concatenate([x_digit_train, x_letter_train], axis=0)
    y_train = np.concatenate([y_digit_train, y_letter_train], axis=0)
    x_test = np.concatenate([x_digit_test, x_letter_test], axis=0)
    y_test = np.concatenate([y_digit_test, y_letter_test], axis=0)

    if additional_data is not None:
        x_extra, y_extra = additional_data
        x_train = np.concatenate([x_train, x_extra.astype("float32")], axis=0)
        y_train = np.concatenate([y_train, y_extra.astype("int64")], axis=0)
        print(f"[Train] Added {len(x_extra)} user correction samples.")

    x_train, y_train = _balance_classes(x_train, y_train)
    x_test, y_test = _balance_classes(x_test, y_test, max_per_class=1200)

    print(f"[Data] Balanced train: {len(x_train)} samples")
    print(f"[Data] Balanced test: {len(x_test)} samples")
    print("[Data] Class mapping: 0-9 digits, 10-35 letters A-Z")
    return x_train, y_train, x_test, y_test


def _make_augmenter():
    return keras.preprocessing.image.ImageDataGenerator(
        rotation_range=12,
        zoom_range=0.14,
        width_shift_range=0.12,
        height_shift_range=0.12,
        brightness_range=(0.75, 1.25),
        fill_mode="constant",
        cval=0.0,
    )


def train_model(
    model=None,
    epochs=EPOCHS,
    batch_size=BATCH_SIZE,
    model_save_path=MODEL_SAVE_PATH,
    plot_dir=PLOT_DIR,
    additional_data=None,
):
    """Train, evaluate, save plots, and persist the best 36-class CNN."""
    os.makedirs(os.path.dirname(model_save_path), exist_ok=True)
    os.makedirs(plot_dir, exist_ok=True)

    x_all, y_all, x_test, y_test = load_combined_dataset(additional_data=additional_data)
    x_train, x_val, y_train, y_val = train_test_split(
        x_all,
        y_all,
        test_size=VALIDATION_SPLIT,
        random_state=SEED,
        stratify=y_all,
    )

    if model is None:
        model = build_model()
    model.summary()

    callbacks = [
        keras.callbacks.ModelCheckpoint(
            filepath=model_save_path,
            monitor="val_accuracy",
            save_best_only=True,
            verbose=1,
        ),
        keras.callbacks.ReduceLROnPlateau(
            monitor="val_loss",
            factor=0.5,
            patience=3,
            min_lr=1e-6,
            verbose=1,
        ),
        keras.callbacks.EarlyStopping(
            monitor="val_accuracy",
            patience=6,
            restore_best_weights=True,
            verbose=1,
        ),
    ]

    augmenter = _make_augmenter()
    train_flow = augmenter.flow(x_train, y_train, batch_size=batch_size, shuffle=True, seed=SEED)

    print(f"\n[Train] Starting training for {epochs} epochs...")
    history = model.fit(
        train_flow,
        epochs=epochs,
        steps_per_epoch=max(1, len(x_train) // batch_size),
        validation_data=(x_val, y_val),
        callbacks=callbacks,
        verbose=1,
    )

    print("\n[Train] Evaluating on balanced test set...")
    test_loss, test_acc = model.evaluate(x_test, y_test, verbose=0)
    model.save(model_save_path)
    print(f"[Train] Test Loss: {test_loss:.4f} | Test Accuracy: {test_acc:.4f}")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    _save_training_plots(history, plot_dir, timestamp)
    _save_confusion_matrix(model, x_test, y_test, plot_dir, timestamp)

    hist_dict = {
        "accuracy": [float(v) for v in history.history.get("accuracy", [])],
        "val_accuracy": [float(v) for v in history.history.get("val_accuracy", [])],
        "loss": [float(v) for v in history.history.get("loss", [])],
        "val_loss": [float(v) for v in history.history.get("val_loss", [])],
        "test_accuracy": float(test_acc),
        "test_loss": float(test_loss),
        "epochs": len(history.history.get("accuracy", [])),
        "timestamp": timestamp,
    }
    print(f"\n[Train] Model saved to: {model_save_path}")
    return hist_dict


def _save_training_plots(history, plot_dir, timestamp):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.patch.set_facecolor("#04040f")
    epochs_range = range(1, len(history.history.get("accuracy", [])) + 1)

    ax1.set_facecolor("#080818")
    ax1.plot(epochs_range, history.history.get("accuracy", []), color="#00e5ff", linewidth=2, label="Train")
    ax1.plot(epochs_range, history.history.get("val_accuracy", []), color="#00ff9d", linewidth=2, label="Validation")
    ax1.set_title("Model Accuracy", color="white", fontsize=14, pad=10)
    ax1.set_xlabel("Epoch", color="#9aa8c7")
    ax1.set_ylabel("Accuracy", color="#9aa8c7")
    ax1.legend(facecolor="#0d0d22", labelcolor="white")
    ax1.tick_params(colors="#9aa8c7")
    ax1.grid(True, color="#17324a", alpha=0.45)

    ax2.set_facecolor("#080818")
    ax2.plot(epochs_range, history.history.get("loss", []), color="#00e5ff", linewidth=2, label="Train")
    ax2.plot(epochs_range, history.history.get("val_loss", []), color="#ff4d6d", linewidth=2, label="Validation")
    ax2.set_title("Model Loss", color="white", fontsize=14, pad=10)
    ax2.set_xlabel("Epoch", color="#9aa8c7")
    ax2.set_ylabel("Loss", color="#9aa8c7")
    ax2.legend(facecolor="#0d0d22", labelcolor="white")
    ax2.tick_params(colors="#9aa8c7")
    ax2.grid(True, color="#17324a", alpha=0.45)

    plt.tight_layout()
    path = os.path.join(plot_dir, f"training_curves_{timestamp}.png")
    latest = os.path.join(plot_dir, "training_curves_latest.png")
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="#04040f")
    fig.savefig(latest, dpi=150, bbox_inches="tight", facecolor="#04040f")
    plt.close(fig)
    print(f"[Plot] Training curves saved: {path}")


def _save_confusion_matrix(model, x_test, y_test, plot_dir, timestamp, max_samples=3000):
    from sklearn.metrics import confusion_matrix
    import seaborn as sns

    if len(x_test) > max_samples:
        rng = np.random.default_rng(SEED)
        idx = rng.choice(len(x_test), max_samples, replace=False)
        x_test = x_test[idx]
        y_test = y_test[idx]

    y_pred = np.argmax(model.predict(x_test, verbose=0), axis=1)
    cm = confusion_matrix(y_test, y_pred, labels=list(range(NUM_CLASSES)))
    cm_norm = cm.astype("float") / (cm.sum(axis=1, keepdims=True) + 1e-8)

    fig, ax = plt.subplots(figsize=(16, 14))
    fig.patch.set_facecolor("#04040f")
    ax.set_facecolor("#04040f")
    sns.heatmap(
        cm_norm,
        annot=False,
        fmt=".2f",
        cmap="Blues",
        xticklabels=CLASSES,
        yticklabels=CLASSES,
        ax=ax,
        linewidths=0.1,
        linecolor="#17324a",
    )
    ax.set_title("Confusion Matrix (Normalized)", color="white", fontsize=16, pad=15)
    ax.set_xlabel("Predicted", color="#9aa8c7", fontsize=12)
    ax.set_ylabel("Actual", color="#9aa8c7", fontsize=12)
    ax.tick_params(colors="#9aa8c7", labelsize=9)

    path = os.path.join(plot_dir, f"confusion_matrix_{timestamp}.png")
    latest = os.path.join(plot_dir, "confusion_matrix_latest.png")
    fig.savefig(path, dpi=120, bbox_inches="tight", facecolor="#04040f")
    fig.savefig(latest, dpi=120, bbox_inches="tight", facecolor="#04040f")
    plt.close(fig)
    print(f"[Plot] Confusion matrix saved: {path}")


if __name__ == "__main__":
    print("=" * 60)
    print("  Handwriting Recognition - Training Pipeline")
    print("=" * 60)
    result = train_model()
    print("\n[Done] Training complete!")
    print(f"  Final Test Accuracy: {result['test_accuracy']:.4f}")
