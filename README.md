# Benchwork recovery lab

Can a restored PostgreSQL database give the next open workshop seat to the right visitor? This lab uses the three-seat queue from [Benchwork](https://github.com/GreatlyDev/workshop-waitlist) and fictional visitors to answer that question.

Each feature starts on its own branch and reaches `main` through a pull request.

## Sample queue

The lab uses [Benchwork's PostgreSQL migration at bdc920d](https://github.com/GreatlyDev/workshop-waitlist/blob/bdc920d95f5c31122d5781f4cd79acf037000e34/db/001_workshop.sql). The seed calls the same reservation function as the app. One early visitor cancels, leaving a gap in the queue IDs. The remaining visitors have these places.

| Confirmed seats, in order | Waitlist, in order |
| --- | --- |
| first, second, third | fourth, fifth, sixth |

The sample uses synthetic tokens. Every registration has Benchwork's original 30-minute expiry.

## Run the drill

Start Docker with Linux containers and install Python 3.9 or later. From the repo root, run:

```sh
python drill.py
```

The script starts PostgreSQL 17, seeds the queue, and writes a custom-format `pg_dump` archive and SHA-256 checksum to a new folder under `artifacts/`. It removes the source container before it starts a second server. Both servers accept connections only inside their own container.

On the empty target, `pg_restore` runs in one transaction. The drill compares all six rows with the source, including queue IDs, token hashes and expiry timestamps. It checks each visitor's seat or waitlist position through Benchwork's SQL function. Then it registers a seventh visitor and cancels the second visitor's seat. The fourth visitor must move into the open seat, with fifth, sixth and seventh still waiting in that order.

A passing run writes `report.json` beside the archive. The elapsed time starts after source removal and ends once the restored rows and visitor positions pass. It includes starting the replacement server. Absolute expiry timestamps survive recovery, so a later restore of the same archive will show expired registrations once their original 30 minutes have passed.

## Inspect a CI run

[GitHub Actions](https://github.com/GreatlyDev/benchwork-recovery-lab/actions/workflows/recovery.yml) runs the same drill on pull requests and merges to `main`. Open a run summary for its seat order, promotion result, elapsed time and archive checksum. Each successful run keeps its JSON report for 14 days. To repeat the drill from GitHub, open the workflow and select **Run workflow**.
