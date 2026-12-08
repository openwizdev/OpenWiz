# R1 red run

Class: output. The API check treated wake as a Docker-native session operation.
The V1 presence check could pass while the file and its downstream copy both
said the driver could not proceed. It also missed that the original start
command made the first turn the container's primary process, so the next
exec could fail after that turn exited.

`sh docs/evidence/4216/check-review.sh` checked the record at e467cdc.
The same command with the saved API-check comment from #3483 as its file
argument returned the identical output. The two inputs matched byte for byte.

```text
FAIL: API disposition permits implementation
FAIL: container stays available between turns
FAIL: wake runs the harness with the saved session
FAIL: running follows the exec turn, including its completion
Exit 1
```
