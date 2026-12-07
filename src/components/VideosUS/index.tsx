import {useRef} from 'react';
import useBaseUrl from '@docusaurus/useBaseUrl';
import manifest from '@site/static/videos/comportamento-funcional/manifest.json';
import manifestCli from '@site/static/videos/comportamento-funcional/manifest-cli.json';
import styles from './styles.module.css';

/**
 * Um vídeo corrido por US. Os do Front vêm dos E2E (scripts/e2e-videos.mjs do Front, manifest.json); os do CLI ficam
 * no manifest-cli.json, à parte para o script do Front não apagá-los ao regenerar. Cada CA da lista leva o vídeo ao
 * trecho em que o critério é verificado.
 */
type Teste = {titulo: string; status: string; inicio: number};
// rotulo substitui o "CA<n>" em casos que não são critério da US (ex.: um bug corrigido)
type Criterio = {ca: number; rotulo?: string; titulo: string; inicio: number; testes: Teste[]};
type Us = {id: string; issue?: string; video: string; duracao: number; criterios: Criterio[]};

const tempo = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

function VideoUs({us}: {us: Us}) {
  const video = useRef<HTMLVideoElement>(null);
  const src = useBaseUrl(`/videos/comportamento-funcional/${us.video}`);
  const ir = (inicio: number) => {
    if (!video.current) return;
    video.current.currentTime = inicio;
    void video.current.play();
  };

  return (
    <section className={styles.us}>
      <h2 id={us.id.toLowerCase().replace('.', '-')}>
        {us.id}
        {us.issue && (
          <a className={styles.issue} href={us.issue}>
            issue
          </a>
        )}
      </h2>
      <video ref={video} className={styles.video} src={src} controls preload="metadata" />
      <ol className={styles.criterios}>
        {us.criterios.map((criterio) => (
          <li key={criterio.ca}>
            <button type="button" className={styles.tempo} onClick={() => ir(criterio.inicio)}>
              {tempo(criterio.inicio)}
            </button>
            <strong>{criterio.rotulo ?? `CA${criterio.ca}`}</strong> {criterio.titulo}
            <ul>
              {criterio.testes.map((teste) => (
                <li key={`${teste.inicio}-${teste.titulo}`}>
                  <button type="button" className={styles.tempo} onClick={() => ir(teste.inicio)}>
                    {tempo(teste.inicio)}
                  </button>
                  {teste.titulo} <span className={styles[teste.status] ?? styles.status}>{teste.status}</span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function VideosUS() {
  const lista = [...(manifest.us as Us[]), ...(manifestCli.us as Us[])].sort((a, b) =>
    a.id.localeCompare(b.id, undefined, {numeric: true}),
  );
  if (!lista.length) return <p>Os vídeos ainda não foram gerados.</p>;
  return (
    <>
      {lista.map((us) => (
        <VideoUs key={us.id} us={us} />
      ))}
    </>
  );
}
