mkdir -p converted && find . -maxdepth 1 -type f -name '*.mp4' -size +9M -exec ffmpeg -n -i {} -c:v av1_nvenc -preset p5 -rc vbr -cq 26 -b:v 0 -c:a copy converted/{} \;

ffmpeg -n -i input.mp4 \
  -c:v av1_nvenc -preset p7 -tune hq -multipass fullres \
  -rc vbr -cq 35 -b:v 0 \
  -pix_fmt p010le \
  -spatial-aq 1 -temporal-aq 1 -aq-strength 10 \
  -rc-lookahead 32 \
  -c:a copy output.mp4

python test/test-pixverse-video.py --model v6 --prompt samples/prompt-madmax.txt --image samples/char-madmax.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v6 --prompt samples/prompt-toon.txt --image samples/char-toon.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v6 --prompt samples/prompt-sensual.txt --image samples/char-sensual.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v6 --prompt samples/prompt-gown.txt --image samples/char-gown.jpg --duration 6 --resolution 1080p

python test/test-pixverse-video.py --model v7 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p

python test/test-fal-video.py --model kling/v4.5-preview/image-to-video --prompt samples/prompt-madmax.txt --image samples/char-madmax.jpg --duration 6 --resolution 1080p 
python test/test-fal-video.py --model kling/v4.5-preview/image-to-video --prompt samples/prompt-toon.txt --image samples/char-toon.jpg --duration 6 --resolution 1080p
python test/test-fal-video.py --model kling/v4.5-preview/image-to-video --prompt samples/prompt-sensual.txt --image samples/char-sensual.jpg --duration 6 --resolution 1080p
python test/test-fal-video.py --model kling/v4.5-preview/image-to-video --prompt samples/prompt-gown.txt --image samples/char-gown.jpg --duration 6 --resolution 1080p

python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 720p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 720p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 720p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 720p

python test/test-vidlab-video.py --model muse-video-2 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 720p & 
python test/test-vidlab-video.py --model muse-video-2 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 720p & 
python test/test-vidlab-video.py --model muse-video-2 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 720p & 
python test/test-vidlab-video.py --model muse-video-2 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 720p & 


python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p

Create `test/samples.sh`
Goal is to generate bash script that can automatically generate samples video for following models:
- SeeDance-2.5 | MAGI-2 | Wan-3.0 | HappyWan | PixVerse-V7 | Kling-4.5 | Muse-Video-2
- and using following prompt/ref combinations: kitchen, madmax, natgeo, sensual, toon, gown

Notes:
- exact model names may differ depending on the provider
- not all providers implement all models, so check in order or availability
- we only need one video/prompt combo, not redo for each provider)
- providers preference list: KIE, VidLab, PixVerse, FAL
- not all models are 1080p capable, if not use 720p

Run discovery of providers as needed.

Example:
```shell
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
```

If anything is unclear, ask.
