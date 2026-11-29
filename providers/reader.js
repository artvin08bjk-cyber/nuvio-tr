const JSON_URL = "https://raw.githubusercontent.com/artvin08bjk-cyber/nuvio-tr/main/videos.json";

function getStreams(tmdbId, mediaType, season, episode) {
  return fetch(JSON_URL, {
    headers: {
      "Accept": "application/json",
      "Cache-Control": "no-cache"
    }
  })
    .then((res) => (res.ok ? res.json() : null))
    .then((data) => {
      if (!data || !Array.isArray(data.videos)) return [];

      return data.videos
        .filter((item) => {
          if (!item.url) return false;
          if (String(item.tmdbId) !== String(tmdbId)) return false;
          if (item.type && item.type !== mediaType) return false;

          if (mediaType === "tv") {
            return (
              Number(item.season) === Number(season) &&
              Number(item.episode) === Number(episode)
            );
          }
          return true;
        })
        .map((item) => {
          const stream = {
            name: item.name || "Özel Kaynak",
            title: item.title || item.quality || "Yayın",
            url: item.url,
            quality: item.quality || "1080p"
          };
          if (item.referer) {
            stream.headers = { Referer: item.referer };
          }
          return stream;
        });
    })
    .catch(() => []);
}

module.exports = { getStreams };
