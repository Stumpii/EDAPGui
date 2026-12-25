# Overview
Roboflow is used for annotation only. 
It can do training as well, but we do local training with the annotated data. 
This gives us more control on the model.

There are two models used, one for Compass and one for Target. 
It is necessary to perform all the steps below twice, once for each model.

1. Roboflow for annotation
2. Local training of the model

# Roboflow
1. Upload
2. Annotate
3. Dateset
3. Versions
4. Download

## Upload
1. Upload images to be annotated.
## Annotate
1. Annotate unassigned.
1. Label Myself.
1. Use existing classes and select objects.
## Dataset
Nothing typically needs to be done with the dataset.
## Versions
Versions is how we creata a new version of the dataset.
1. Create New Version...
   1. Skip Preprocessing.
   1. Skip Augmentations.
   1. Create.
1. A new version will be created with a new version number (important) 
## Download
1. Download Dataset from Versions.
   1. YOLO26.
   2. Download zip to computer.
   3. Save to Yolo26 folder in EDAP.
   4. Extract to subfolder of same name as zip.

# Training
Training is done locally with the annotations downloaded previously.
1. Train
2. Move files

## Train
There are 2 training python scripts and two training batch files in the Yolo26 folder:
* Yolo_train_compass.py
* Yolo_train_target.py

1. Edit these files and update the version number to match the version created above.
This tells the script the folder to process.
2. Run the scripts or the batch files to start the model training.

## Move files