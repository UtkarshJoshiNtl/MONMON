# MONMON

tiny system monitor in c.

```
gcc -O2 -o monitor monitor.c
./monitor
```

shows cpu %, cpu temp, mem, gpu. ctrl+c to quit.

- cpu: `/proc/stat` delta
- cpu temp: `/sys/class/thermal/thermal_zone*/temp` (shows `n/a` if not exposed, e.g. some VMs/containers)
- mem: `/proc/meminfo`
- gpu: `nvidia-smi` (util, temp, power; shows `n/a` if not present)

*For Linux devices only(WSL works... mostly, no cpu temp)
*Also no non-nvidia gpu support. backwards I know.
