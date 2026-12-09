# Benchwork recovery lab

Can a restored PostgreSQL database give the next open workshop seat to the right visitor? This lab uses the three-seat queue from [Benchwork](https://github.com/GreatlyDev/workshop-waitlist) and fictional visitors to answer that question.

Each feature starts on its own branch and reaches `main` through a pull request.

## Sample queue

The lab uses [Benchwork's PostgreSQL migration at bdc920d](https://github.com/GreatlyDev/workshop-waitlist/blob/bdc920d95f5c31122d5781f4cd79acf037000e34/db/001_workshop.sql). The seed calls the same reservation function as the app. One early visitor cancels, leaving a gap in the queue IDs. The remaining visitors have these places.

| Confirmed seats, in order | Waitlist, in order |
| --- | --- |
| first, second, third | fourth, fifth, sixth |

The sample uses synthetic tokens. Every registration has Benchwork's original 30-minute expiry.
