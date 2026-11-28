import {
  ApplicationConfig,
  isDevMode,
  provideBrowserGlobalErrorListeners,
  provideZonelessChangeDetection
} from '@angular/core';

import {
  provideHttpClient,
  withFetch
} from '@angular/common/http';

import {
  provideRouter
} from '@angular/router';

import {
  provideServiceWorker
} from '@angular/service-worker';

import {
  routes
} from './app.routes';


export const appConfig: ApplicationConfig = {

  providers: [

    provideBrowserGlobalErrorListeners(),

    provideZonelessChangeDetection(),

    provideRouter(
      routes
    ),

    provideHttpClient(
      withFetch()
    ),

    provideServiceWorker(
      'ngsw-worker.js',
      {
        enabled: !isDevMode(),

        registrationStrategy:
          'registerWhenStable:30000'
      }
    )

  ]

};