from google.cloud import storage


class GCSUploader:
    def __init__(self, bucket_name, credentials_path=None):
        if credentials_path:
            self.client = storage.Client.from_service_account_json(credentials_path)
        else:
            self.client = storage.Client()
        self.bucket = self.client.bucket(bucket_name)

    def upload_from_bytes(self, data, destination_path, content_type="image/webp"):
        blob = self.bucket.blob(destination_path)
        blob.upload_from_string(data, content_type=content_type)
        return destination_path

    def file_exists(self, path):
        blob = self.bucket.blob(path)
        return blob.exists()
