# The trunk rtpengine (ADR 0018): the stack's rtpengine image plus Debian's libavcodec built with the
# AMR encoders (opencore-amr, vo-amrwbenc), so it can convert the phones' AMR-WB and AMR to the
# carrier's G.711 A-law and back. The phones' own rtpengine is not changed.
#
# Build on the voice VM:  docker build -t ratel_rtpengine_trunk ~/docker_open5gs/rtpengine-trunk
# Check:                  docker run --rm --entrypoint rtpengine ratel_rtpengine_trunk --codecs | grep AMR
#                         (both AMR and AMR-WB must say "fully supported")
FROM docker_rtpengine

RUN apt-get update \
	&& apt-get install -y --no-install-recommends libavcodec-extra59 \
	&& rm -rf /var/lib/apt/lists/* \
	&& rtpengine --codecs | grep -E '^ *AMR(-WB)?: fully supported$' | wc -l | grep -qx 2

ENTRYPOINT ["rtpengine"]
