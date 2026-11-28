import { Injectable, inject, isDevMode } from '@angular/core';
import { SwUpdate, VersionReadyEvent } from '@angular/service-worker';
import { filter } from 'rxjs/operators';

@Injectable({ providedIn: 'root' })
export class PwaUpdateService {
  private readonly updates = inject(SwUpdate);

  initialize(): void {
    if (isDevMode() || !this.updates.isEnabled) {
      return;
    }

    this.updates.versionUpdates
      .pipe(
        filter(
          (event): event is VersionReadyEvent =>
            event.type === 'VERSION_READY'
        )
      )
      .subscribe(() => {
        const reload = window.confirm(
          'Eine neue Version des EV Charging Planner ist verfügbar. Jetzt aktualisieren?'
        );

        if (reload) {
          window.location.reload();
        }
      });
  }
}
