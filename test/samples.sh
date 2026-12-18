# Sample gallery: 7 target models x 6 prompt/ref combos.
# Provider preference KIE > VidLab > PixVerse > FAL; fallbacks where KIE lacks a model:
#   seedance-2.5, magi-2 -> VidLab (KIE has no seedance video or MAGI models).
#   Kling-4.5 -> KIE kling-4.5-preview/image-to-video (i2v first frame; the KIE adapter
#   maps kling45 to first_frame_url).
#   PixVerse-V7 -> native PixVerse CLI (KIE's pixverse-v7 fusion endpoint needs
#   image_references, which the generic KIE adapter does not build).
# Muse-Video-2 is 720p-only; all other selected models support 1080p.
# Run from the repository root with venv activated and provider API keys set;
# the test CLIs skip combos whose output MP4 already exists under tmp/.

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-kitchen.txt --image samples/char-kitchen.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-kitchen.txt --ref samples/char-kitchen.jpg --duration 6 --resolution 720p &

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-madmax.txt --image samples/char-madmax.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-madmax.txt --ref samples/char-madmax.jpg --duration 6 --resolution 720p &

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-natgeo.txt --image samples/char-natgeo.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-natgeo.txt --ref samples/char-natgeo.jpg --duration 6 --resolution 720p &

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-sensual.txt --image samples/char-sensual.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-sensual.txt --ref samples/char-sensual.jpg --duration 6 --resolution 720p &

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-toon.txt --image samples/char-toon.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-toon.txt --ref samples/char-toon.jpg --duration 6 --resolution 720p &

python test/test-vidlab-video.py --model seedance-2.5 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-vidlab-video.py --model magi-2 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model wan/3-0-video --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model happywan/video --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-pixverse-video.py --model v7 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model kling-4.5-preview/image-to-video --prompt samples/prompt-gown.txt --image samples/char-gown.jpg --duration 6 --resolution 1080p &
python test/test-kie-video.py --model muse/video-2-0 --prompt samples/prompt-gown.txt --ref samples/char-gown.jpg --duration 6 --resolution 720p &
