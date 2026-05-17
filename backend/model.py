"""CNN model and canonical class mapping for handwriting recognition."""

import os

from tensorflow import keras
from tensorflow.keras import layers, models


# Canonical output contract:
#   0-9   -> digits
#   10-35 -> uppercase letters A-Z
DIGIT_CLASSES = [str(i) for i in range(10)]
LETTER_CLASSES = [chr(i) for i in range(ord("A"), ord("Z") + 1)]
CLASSES = DIGIT_CLASSES + LETTER_CLASSES
NUM_CLASSES = len(CLASSES)
DIGIT_INDICES = list(range(10))
LETTER_INDICES = list(range(10, 36))
CLASS_TO_INDEX = {label: idx for idx, label in enumerate(CLASSES)}


def build_model(input_shape=(28, 28, 1), num_classes=NUM_CLASSES):
    """Build a stronger 36-class CNN for MNIST + EMNIST style glyphs."""
    model = models.Sequential(name="HandwritingCNN")
    model.add(layers.Input(shape=input_shape, name="input_layer"))

    model.add(layers.Conv2D(32, (3, 3), padding="same", activation="relu", name="conv1"))
    model.add(layers.BatchNormalization(name="bn_conv1"))
    model.add(layers.Conv2D(32, (3, 3), padding="same", activation="relu", name="conv1b"))
    model.add(layers.BatchNormalization(name="bn_conv1b"))
    model.add(layers.MaxPooling2D((2, 2), name="pool1"))
    model.add(layers.Dropout(0.20, name="dropout1"))

    model.add(layers.Conv2D(64, (3, 3), padding="same", activation="relu", name="conv2"))
    model.add(layers.BatchNormalization(name="bn_conv2"))
    model.add(layers.Conv2D(64, (3, 3), padding="same", activation="relu", name="conv2b"))
    model.add(layers.BatchNormalization(name="bn_conv2b"))
    model.add(layers.MaxPooling2D((2, 2), name="pool2"))
    model.add(layers.Dropout(0.25, name="dropout2"))

    model.add(layers.Conv2D(128, (3, 3), padding="same", activation="relu", name="conv3"))
    model.add(layers.BatchNormalization(name="bn_conv3"))
    model.add(layers.MaxPooling2D((2, 2), name="pool3"))
    model.add(layers.Dropout(0.30, name="dropout3"))

    model.add(layers.Flatten(name="flatten"))
    model.add(layers.Dense(256, activation="relu", name="dense1"))
    model.add(layers.BatchNormalization(name="bn_dense1"))
    model.add(layers.Dropout(0.50, name="dropout4"))
    model.add(layers.Dense(128, activation="relu", name="dense2"))
    model.add(layers.BatchNormalization(name="bn_dense2"))
    model.add(layers.Dropout(0.35, name="dropout5"))
    model.add(layers.Dense(num_classes, activation="softmax", name="output_layer"))

    model.compile(
        optimizer=keras.optimizers.Adam(learning_rate=0.001),
        loss="sparse_categorical_crossentropy",
        metrics=["accuracy"],
    )
    return model


def get_model_summary_dict(model):
    """Return model architecture data for the frontend visualization."""
    summary = {
        "total_params": model.count_params(),
        "layers": [],
    }

    for layer in model.layers:
        summary["layers"].append(
            {
                "name": layer.name,
                "type": type(layer).__name__,
                "output_shape": str(layer.output_shape)
                if hasattr(layer, "output_shape")
                else "N/A",
            }
        )

    return summary


def load_or_create_model(model_path="model/saved_model.h5"):
    """Load a saved 36-class model, or create an untrained model."""
    if os.path.exists(model_path):
        print(f"[Model] Loading existing model from: {model_path}")
        try:
            model = keras.models.load_model(model_path)
            output_shape = model.output_shape
            if output_shape[-1] != NUM_CLASSES:
                raise ValueError(f"Expected {NUM_CLASSES} outputs, got {output_shape[-1]}")
            print("[Model] Model loaded successfully.")
            return model
        except Exception as exc:
            print(f"[Model] Failed to load model: {exc}. Creating new model.")

    print("[Model] No compatible saved model found. Building new model.")
    return build_model()


if __name__ == "__main__":
    cnn = build_model()
    cnn.summary()
    print(f"\nTotal Classes: {NUM_CLASSES}")
    print(f"Class Labels: {CLASSES}")
