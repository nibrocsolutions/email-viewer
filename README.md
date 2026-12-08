# Mail

Mail is a private inbox for the raw email files Amazon SES writes into an S3 bucket. A pull downloads files the app has not saved yet. Until a file is pulled, it is not shown. The same file is not downloaded again.

The app is a Python web service (FastAPI, server-rendered HTML, Postgres) packaged with Docker Compose, the same shape as Daybook. It is meant to run on a Raspberry Pi or any other Docker host, and to be used from Chrome on a computer and from Safari on an iPhone.

## Run with Docker

Docker Compose starts Postgres and the web app in the background. Port 8066 is published on the machine's network addresses, so a phone on the same network opens it the way it would open any other service there. On the machine itself, `http://localhost:8066` also works.

Use a 64-bit operating system. The Postgres image used here is built for 64-bit Raspberry Pi OS, not 32-bit.

```bash
git clone https://github.com/nibrocsolutions/email-viewer.git
cd email-viewer
cp .env.example .env
docker compose up --build -d
```

`hostname -I` prints this machine's address. Open `http://<that-address>:8066` from a phone or another computer, for example `http://192.168.1.20:8066`. Daybook, if you run it on the same machine, stays on port 8055.

Sign in with the admin account from `.env`. The defaults are only for a first look on your own machine:

| | |
|---|---|
| Admin | `admin@nibrocsolutions.com` / `changeme` |

Change `ADMIN_PASSWORD` before anyone else can open the app. Restart after changing it. The stored password is updated on boot.

`-d` leaves the containers running and gives the prompt back. Stop with `docker compose down`. Mail you have already pulled is kept in the `mail-data` and `mail-db` volumes.

## What Amazon puts in the bucket

Amazon SES can receive mail and write each message to S3. The object is the raw email, headers and body, in the form the message arrived. It is not a JSON notification. One object is one message. A receipt rule can add a key prefix such as `incoming/`.

This app lists that bucket, downloads objects it has not handled, and parses them as email. It remembers the bucket and object key. The next pull skips those keys. If the same `Message-ID` shows up under a second key, the second copy is not added to the inbox, and that key is remembered too.

The app never deletes or changes objects in S3, and it does not send mail.

The IAM user or role needs only:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::YOUR_BUCKET"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject"],
      "Resource": "arn:aws:s3:::YOUR_BUCKET/*"
    }
  ]
}
```

Set the bucket on **Admin**, or put the same values in `.env` before the first start:

```bash
S3_BUCKET=your-bucket-name
S3_PREFIX=incoming
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
```

Values saved on Admin are kept in this device's database and are used instead of the environment. The next pull uses them, including Pull now. The app does not need a restart. The secret access key is stored there and is not shown again. Leave the access key blank to use the usual AWS credential chain (a shared credentials file or a role). `S3_PREFIX` is optional. `incoming` is treated as the folder `incoming/`. `AWS_REGION` should be the bucket's region. `S3_ENDPOINT_URL` is only for an S3-compatible service. `AWS_SESSION_TOKEN`, when you use one, stays in the environment.

A pull that finds a large backlog saves 100 new messages at a time and continues until it is caught up. After that it waits for the schedule. Files larger than 40 MB, empty files, and files that are not email are set aside and are not retried. A download error is retried up to five times.

## New mail alert

Admin can send a phone notification when a pull saves at least one new message. A pull that only finds mail it already has stays quiet.

The notification is an [ntfy](https://ntfy.sh) topic. Install the ntfy app on your phone, subscribe to a long topic name, and paste `https://ntfy.sh/that-topic` into **New mail alert**. A locked topic can also take an access token. **Send test** checks the phone before any mail arrives. Leave the topic blank to turn alerts off.

## Schedule

The first schedule is hourly. **Admin** has a dropdown to change it:

- Every 15 minutes
- Every 30 minutes
- Hourly
- Every 2 hours
- Every 6 hours
- Once a day

Save the schedule, or press **Pull now**. The page shows the last pull: how many messages were imported, how many were already pulled, and whether anything failed.

## Reading mail

The inbox is the mail that has been pulled onto this device. Unread and Starred are filters on that saved mail. Search looks at the sender, subject, and preview.

Opening a message marks it read. You can star it, mark it unread, and download the original file and any attachments. HTML is shown without scripts. Remote images stay off until you press **Load images**. The server fetches those images itself and refuses private, loopback, and link-local addresses, including the cloud metadata address.

Safari on an iPhone gets a single column: the list, then the message, with a back link to the folder you came from. A wide window shows the folder list, the message list, and the open message together. The layout follows the phone's light or dark appearance.

`SEED_DEMO=true` loads three sample messages when no bucket is configured and the inbox is empty, so the screens can be looked at before AWS is set up. Samples are marked Sample. Leave `SEED_DEMO` false when you want only pulled mail.

## Run without Docker

Python 3.12. SQLite is used when `DATABASE_URL` is unset, which is enough for a local look.

```bash
python3 -m pip install -r requirements.txt
ENV=development SEED_DEMO=true python3 -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8066
```

Tests:

```bash
python3 -m pip install -r requirements.txt -r requirements-dev.txt
python3 -m pytest
```

## Production

Put TLS in front of the app and set:

- `ENV=production` (refuses a short `SESSION_SECRET` and a weak admin password)
- `SESSION_SECRET` to a unique value of at least 32 characters
- `ADMIN_EMAIL` and a strong `ADMIN_PASSWORD` before the first boot
- `DATABASE_URL=postgresql+psycopg://...` when you are not using the Compose file
- `POSTGRES_PASSWORD` to something other than the Compose default
- `APP_BASE_URL` to the public `https://` origin
- `S3_BUCKET`, the region, and credentials

The session cookie is `Secure` when `ENV=production`. Compose publishes port 8066 on every interface. Put TLS in front of that port when the inbox is reached from outside the home network.

## Layout

```
app/            FastAPI app, templates, and static files
app/mail/       S3 pull, MIME parsing, HTML cleaning
tests/          pytest against a temporary SQLite file
Dockerfile      non-root image, uvicorn on port 8066
docker-compose.yml
```
