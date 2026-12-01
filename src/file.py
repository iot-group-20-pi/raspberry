from __future__ import annotations

import os
from multiprocessing import Process, Queue

import cv2
from numpy.typing import NDArray

from utils.config import env

# Tuple of (datetime ISO, annotated image NDArray|None)
FILE_DATA = tuple[str, NDArray | None]


def file_thread(in_q: Queue[FILE_DATA], upload=False):
    from pathlib import Path

    uploader_q: Queue[str] | None = None
    if upload:
        uploader_q = Queue()
        uploader_p = Process(target=_uploader_process, args=(uploader_q,))
        uploader_p.start()

    while True:
        iso_datetime, annotated_img = in_q.get()

        date_str, time_str = iso_datetime.split("T")

        date_folder = os.path.join(env["DATA_FOLDER"], date_str)
        Path(date_folder).mkdir(parents=True, exist_ok=True)

        if annotated_img is not None:
            filepath = os.path.join(date_folder, f"{time_str}.jpg")
            cv2.imwrite(filepath, annotated_img)

            if uploader_q is not None:
                uploader_q.put(filepath)


def _uploader_process(in_q: Queue[str]):
    import boto3
    from boto3.s3.transfer import S3UploadFailedError

    s3_client = boto3.client(
        "s3",
        region_name=env["AWS"]["REGION_NAME"],
        aws_access_key_id=env["AWS"]["ACCESS_KEY_ID"],
        aws_secret_access_key=env["AWS"]["SECRET_ACCESS_KEY"],
    )

    while True:
        filepath = in_q.get()
        filename = "/".join(filepath.split("/")[-2:])

        try:
            with open(filepath, "rb") as file:
                s3_client.put_object(Bucket=env["BUCKET_NAME"], Key=filename, Body=file)

        except S3UploadFailedError as err:
            print(f"Couldn't upload file {filename} to {bucket.name}.")
            print(f"\t{err}")
